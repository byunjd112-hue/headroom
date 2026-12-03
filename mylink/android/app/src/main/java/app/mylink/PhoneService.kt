package app.mylink

import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.Context
import android.content.Intent
import android.content.pm.ServiceInfo
import android.media.MediaScannerConnection
import android.os.Build
import android.os.IBinder
import androidx.core.app.NotificationCompat
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.BufferedSink
import okio.source
import org.json.JSONObject
import java.io.File
import java.net.URLEncoder
import java.util.concurrent.Executors
import java.util.concurrent.TimeUnit

/**
 * While the user has "PC에서 내 폰 파일 사용" switched on, this service keeps one
 * outbound connection to the PC and answers its file requests. The phone never
 * listens for incoming connections, and the service stops the moment the
 * switch is turned off.
 */
class PhoneService : Service() {
    private val work = Executors.newFixedThreadPool(4)
    private val http = OkHttpClient.Builder()
        .connectTimeout(8, TimeUnit.SECONDS)
        .readTimeout(0, TimeUnit.SECONDS)
        .writeTimeout(0, TimeUnit.SECONDS)
        .pingInterval(25, TimeUnit.SECONDS)
        .build()

    @Volatile
    private var running = false
    private var ws: WebSocket? = null
    private var pc: Pc? = null
    private var attempt = 0

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        if (intent?.action == ACTION_STOP) {
            Prefs.setShareEnabled(this, false)
            stopSelf()
            return START_NOT_STICKY
        }
        val p = Prefs.load(this)
        if (p == null || !Prefs.shareEnabled(this)) {
            stopSelf()
            return START_NOT_STICKY
        }
        pc = p
        startFg("PC 연결 대기 중")
        if (!running) {
            running = true
            connect()
        }
        return START_STICKY
    }

    override fun onDestroy() {
        running = false
        ws?.cancel()
        work.shutdownNow()
        super.onDestroy()
    }

    private fun startFg(text: String) {
        val nm = getSystemService(NotificationManager::class.java)
        nm.createNotificationChannel(NotificationChannel(CHANNEL, "PC 연결", NotificationManager.IMPORTANCE_LOW))
        val open = PendingIntent.getActivity(this, 0, Intent(this, MainActivity::class.java), PendingIntent.FLAG_IMMUTABLE)
        val stop = PendingIntent.getService(
            this, 1, Intent(this, PhoneService::class.java).setAction(ACTION_STOP), PendingIntent.FLAG_IMMUTABLE
        )
        val n: Notification = NotificationCompat.Builder(this, CHANNEL)
            .setSmallIcon(R.drawable.ic_stat_link)
            .setContentTitle("PC에서 내 폰 파일 사용 중")
            .setContentText(text)
            .setOngoing(true)
            .setContentIntent(open)
            .addAction(0, "끄기", stop)
            .build()
        if (Build.VERSION.SDK_INT >= 34) {
            startForeground(NOTIF_ID, n, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE)
        } else {
            startForeground(NOTIF_ID, n)
        }
    }

    private fun base() = Link.tunnel(pc!!).base

    private fun auth(b: Request.Builder) = b.header("Authorization", "Bearer ${pc!!.token}")

    private fun connect() {
        if (!running) return
        val url = base().replaceFirst("http", "ws") + "/ws/phone"
        ws = http.newWebSocket(auth(Request.Builder().url(url)).build(), object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                attempt = 0
                startFg("${pc!!.name}에 연결됨")
            }

            override fun onMessage(webSocket: WebSocket, text: String) {
                work.execute { handle(webSocket, text) }
            }

            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                if (response?.code == 401) { // unpaired from the PC side
                    Prefs.setShareEnabled(this@PhoneService, false)
                    stopSelf()
                    return
                }
                retry()
            }

            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = retry()
        })
    }

    private fun retry() {
        if (!running) return
        startFg("PC를 찾는 중…")
        val delay = minOf(30_000L, 2_000L * (1 shl minOf(attempt++, 4)))
        work.execute {
            try {
                Thread.sleep(delay)
                connect()
            } catch (e: InterruptedException) {
                // service is stopping
            }
        }
    }

    private fun handle(socket: WebSocket, text: String) {
        val req = JSONObject(text)
        val reply = JSONObject().put("id", req.optString("id"))
        try {
            val a = req.optJSONObject("args") ?: JSONObject()
            when (req.optString("op")) {
                "list" -> reply.put("data", PhoneFiles.list(a.optString("path")))
                "mkdir" -> PhoneFiles.mkdir(a)
                "rename" -> PhoneFiles.rename(a)
                "delete" -> PhoneFiles.delete(a)
                "move" -> scan(PhoneFiles.moveOrCopy(a, true))
                "copy" -> scan(PhoneFiles.moveOrCopy(a, false))
                "send" -> send(a)
                "recv" -> reply.put("data", recv(a))
                else -> throw PhoneFiles.Refused("지원하지 않는 요청입니다")
            }
            reply.put("ok", true)
        } catch (e: Exception) {
            reply.put("ok", false).put("error", e.message ?: "폰에서 오류가 발생했습니다")
        }
        socket.send(reply.toString())
    }

    /** Phone -> PC: stream the file up as the body of a request the phone initiates. */
    private fun send(a: JSONObject) {
        val f = PhoneFiles.resolve(a.getString("path"))
        if (!f.isFile) throw PhoneFiles.Refused("파일을 찾을 수 없습니다")
        val body = object : RequestBody() {
            override fun contentType() = "application/octet-stream".toMediaType()
            override fun contentLength() = f.length()
            override fun writeTo(sink: BufferedSink) {
                f.source().use { sink.writeAll(it) }
            }
        }
        val rq = auth(Request.Builder().url("${base()}/api/xfer/${a.getString("xfer")}"))
            .header("X-Name", URLEncoder.encode(f.name, "UTF-8").replace("+", "%20"))
            .post(body).build()
        http.newCall(rq).execute().use { if (!it.isSuccessful) throw PhoneFiles.Refused("전송 실패 (${it.code})") }
    }

    /** PC -> phone: download into a temp file, then move into place and index it. */
    private fun recv(a: JSONObject): JSONObject {
        val target = PhoneFiles.target(a.getString("dir"), a.getString("name"))
        val part = File(target.parentFile, ".${target.name}.mylink-part")
        val rq = auth(Request.Builder().url("${base()}/api/xfer/${a.getString("xfer")}")).build()
        try {
            http.newCall(rq).execute().use { resp ->
                if (!resp.isSuccessful) throw PhoneFiles.Refused("전송 실패 (${resp.code})")
                part.outputStream().use { out -> resp.body!!.byteStream().copyTo(out, 64 * 1024) }
            }
            if (!part.renameTo(target)) throw PhoneFiles.Refused("파일을 저장할 수 없습니다")
        } finally {
            part.delete()
        }
        scan(listOf(target))
        return JSONObject().put("name", target.name).put("path", target.path)
    }

    /** Make new files show up in Gallery / Files right away. */
    private fun scan(files: List<File>) {
        val paths = files.flatMap { f -> if (f.isDirectory) f.walkTopDown().filter { it.isFile }.map { it.path }.toList() else listOf(f.path) }
        if (paths.isNotEmpty()) MediaScannerConnection.scanFile(this, paths.toTypedArray(), null, null)
    }

    companion object {
        private const val CHANNEL = "link"
        private const val NOTIF_ID = 1
        private const val ACTION_STOP = "app.mylink.STOP"

        fun sync(c: Context) {
            val i = Intent(c, PhoneService::class.java)
            if (Prefs.shareEnabled(c) && Prefs.load(c) != null) c.startForegroundService(i) else c.stopService(i)
        }
    }
}
