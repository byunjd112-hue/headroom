package app.mylink

import android.content.Intent
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AppCompatActivity
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody
import okhttp3.RequestBody.Companion.toRequestBody
import okio.BufferedSink
import okio.source
import java.net.URLEncoder
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

/** Target of Android's share sheet: sends the shared files (or text) to the PC's Downloads/MyLink folder. */
class ShareActivity : AppCompatActivity() {
    private val http = OkHttpClient.Builder().connectTimeout(8, TimeUnit.SECONDS).readTimeout(0, TimeUnit.SECONDS)
        .writeTimeout(0, TimeUnit.SECONDS).build()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        val pc = Prefs.load(this)
        if (pc == null) {
            Toast.makeText(this, "먼저 MyLink 앱에서 PC와 연결해 주세요", Toast.LENGTH_LONG).show()
            finish()
            return
        }
        val label = TextView(this).apply {
            val pad = (24 * resources.displayMetrics.density).toInt()
            setPadding(pad, pad, pad, pad)
            textSize = 16f
            text = "${pc.name}(으)로 보내는 중…"
        }
        setContentView(label)
        setFinishOnTouchOutside(false)

        val uris = ArrayList<Uri>()
        @Suppress("DEPRECATION")
        when (intent.action) {
            Intent.ACTION_SEND -> intent.getParcelableExtra<Uri>(Intent.EXTRA_STREAM)?.let { uris += it }
            Intent.ACTION_SEND_MULTIPLE -> intent.getParcelableArrayListExtra<Uri>(Intent.EXTRA_STREAM)?.let { uris += it }
        }
        val text = if (uris.isEmpty()) intent.getStringExtra(Intent.EXTRA_TEXT) else null

        thread {
            val base = Link.tunnel(pc).base
            var sent = 0
            var error: String? = null
            fun post(name: String, body: RequestBody) {
                val enc = URLEncoder.encode(name.replace('/', '_').replace('\\', '_'), "UTF-8").replace("+", "%20")
                val rq = Request.Builder().url("$base/api/fs/upload?inbox=1&name=$enc")
                    .header("Authorization", "Bearer ${pc.token}").post(body).build()
                http.newCall(rq).execute().use { if (!it.isSuccessful) throw IllegalStateException("전송 실패 (${it.code})") }
                sent++
            }
            try {
                if (text != null) {
                    val stamp = SimpleDateFormat("yyyyMMdd-HHmmss", Locale.US).format(Date())
                    post("공유한 텍스트 $stamp.txt", text.toRequestBody("text/plain; charset=utf-8".toMediaType()))
                }
                for ((i, uri) in uris.withIndex()) {
                    val (name, size) = describe(uri)
                    runOnUiThread { label.text = "${pc.name}(으)로 보내는 중… (${i + 1}/${uris.size})\n$name" }
                    post(name, object : RequestBody() {
                        override fun contentType() = "application/octet-stream".toMediaType()
                        override fun contentLength() = size
                        override fun writeTo(sink: BufferedSink) {
                            contentResolver.openInputStream(uri)!!.use { sink.writeAll(it.source()) }
                        }
                    })
                }
            } catch (e: Exception) {
                error = if (e is IllegalStateException) e.message else "PC에 연결할 수 없습니다. PC가 켜져 있는지 확인해 주세요."
            }
            runOnUiThread {
                val msg = error ?: if (sent > 0) "PC의 다운로드/MyLink 폴더로 ${sent}개를 보냈습니다" else "보낼 내용이 없습니다"
                Toast.makeText(this, msg, Toast.LENGTH_LONG).show()
                finish()
            }
        }
    }

    private fun describe(uri: Uri): Pair<String, Long> {
        var name = uri.lastPathSegment ?: "파일"
        var size = -1L
        runCatching {
            contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME, OpenableColumns.SIZE), null, null, null)?.use { c ->
                if (c.moveToFirst()) {
                    c.getString(0)?.let { name = it }
                    if (!c.isNull(1)) size = c.getLong(1)
                }
            }
        }
        return name to size
    }
}
