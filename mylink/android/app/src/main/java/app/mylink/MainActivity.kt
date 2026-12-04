package app.mylink

import android.Manifest
import android.app.Activity
import android.content.ContentValues
import android.content.Intent
import android.content.pm.ActivityInfo
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.Environment
import android.provider.MediaStore
import android.provider.Settings
import android.text.InputType
import android.view.View
import android.view.WindowManager
import android.webkit.CookieManager
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.Button
import android.widget.EditText
import android.widget.LinearLayout
import android.widget.ProgressBar
import android.widget.TextView
import android.widget.Toast
import androidx.appcompat.app.AlertDialog
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowCompat
import androidx.core.view.WindowInsetsCompat
import androidx.core.view.WindowInsetsControllerCompat
import com.google.zxing.integration.android.IntentIntegrator
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import org.json.JSONObject
import java.net.URLDecoder
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

class MainActivity : AppCompatActivity() {
    private lateinit var web: WebView
    private lateinit var mainPanel: View
    private lateinit var pairPanel: View
    private lateinit var offline: View
    private lateinit var busy: ProgressBar
    private lateinit var title: TextView

    private var pc: Pc? = null
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var loadFailed = false
    private val http = OkHttpClient.Builder().connectTimeout(8, TimeUnit.SECONDS).readTimeout(0, TimeUnit.SECONDS).build()

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContentView(R.layout.activity_main)
        web = findViewById(R.id.web)
        mainPanel = findViewById(R.id.mainPanel)
        pairPanel = findViewById(R.id.pairPanel)
        offline = findViewById(R.id.offline)
        busy = findViewById(R.id.pairBusy)
        title = findViewById(R.id.title)

        // Keep content clear of the status bar, navigation bar and on-screen keyboard.
        ViewCompat.setOnApplyWindowInsetsListener(findViewById(R.id.root)) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            WindowInsetsCompat.CONSUMED
        }

        findViewById<Button>(R.id.scanBtn).setOnClickListener {
            IntentIntegrator(this)
                .setDesiredBarcodeFormats(IntentIntegrator.QR_CODE)
                .setPrompt("PC 화면의 QR을 비춰 주세요")
                .setBeepEnabled(false)
                .setOrientationLocked(false)
                .initiateScan()
        }
        findViewById<Button>(R.id.manualBtn).setOnClickListener { manualDialog() }
        findViewById<Button>(R.id.retryBtn).setOnClickListener { reload() }
        findViewById<Button>(R.id.menuBtn).setOnClickListener { settingsMenu() }

        setupWeb()
        applyOrientationUi(resources.configuration)
        pc = Prefs.load(this)
        if (pc != null) startMain() else showPair()
        handleLink(intent)
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        handleLink(intent)
    }

    /** Sideways = remote-desktop posture: drop the title bar and system bars so the PC screen fills the phone. */
    private fun applyOrientationUi(cfg: Configuration) {
        val land = (cfg.orientation == Configuration.ORIENTATION_LANDSCAPE || wantFullscreen) && pc != null
        findViewById<View>(R.id.topBar).visibility = if (land) View.GONE else View.VISIBLE
        val bars = WindowCompat.getInsetsController(window, window.decorView)
        if (land) {
            bars.systemBarsBehavior = WindowInsetsControllerCompat.BEHAVIOR_SHOW_TRANSIENT_BARS_BY_SWIPE
            bars.hide(WindowInsetsCompat.Type.systemBars())
        } else {
            bars.show(WindowInsetsCompat.Type.systemBars())
        }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        applyOrientationUi(newConfig)
    }

    private var wantFullscreen = false

    /** Called by the PC's page: the remote screen asks to rotate freely, other tabs hand control back. */
    inner class Bridge {
        @JavascriptInterface
        fun orient(mode: String) {
            runOnUiThread {
                requestedOrientation = when (mode) {
                    "sensor" -> ActivityInfo.SCREEN_ORIENTATION_FULL_SENSOR
                    "landscape" -> ActivityInfo.SCREEN_ORIENTATION_SENSOR_LANDSCAPE
                    "portrait" -> ActivityInfo.SCREEN_ORIENTATION_SENSOR_PORTRAIT
                    else -> ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
                }
            }
        }

        @JavascriptInterface
        fun fullscreen(on: Boolean) {
            runOnUiThread {
                wantFullscreen = on
                applyOrientationUi(resources.configuration)
            }
        }
    }

    override fun onWindowFocusChanged(hasFocus: Boolean) {
        super.onWindowFocusChanged(hasFocus)
        if (hasFocus) applyOrientationUi(resources.configuration) // system bars come back after dialogs / the keyboard
    }

    override fun onResume() {
        super.onResume()
        syncHosts()
        PhoneService.sync(this)
    }

    // ---------------------------------------------------------------- pairing

    private fun handleLink(intent: Intent?) {
        val uri = intent?.data ?: return
        if (uri.scheme == "mylink" && uri.host == "pair") {
            intent.data = null
            pairFromUri(uri)
        }
    }

    private fun pairFromUri(uri: Uri) {
        val hosts = uri.getQueryParameter("h").orEmpty().split(",").filter { it.isNotBlank() }
        val port = uri.getQueryParameter("p")?.toIntOrNull()
        val fp = uri.getQueryParameter("fp").orEmpty().lowercase()
        val code = uri.getQueryParameter("c").orEmpty()
        if (hosts.isEmpty() || port == null || !fp.matches(Regex("[0-9a-f]{64}")) || code.isEmpty()) {
            alert("MyLink 연결 QR이 아닙니다.")
            return
        }
        val go = { pair(hosts, port, fp, code) }
        if (pc != null) {
            AlertDialog.Builder(this).setMessage("이미 '${pc!!.name}'에 연결되어 있습니다. 새 PC로 바꿀까요?")
                .setPositiveButton("바꾸기") { _, _ -> go() }.setNegativeButton("취소", null).show()
        } else go()
    }

    private fun pair(hosts: List<String>, port: Int, fp: String, code: String) {
        busy.visibility = View.VISIBLE
        thread {
            val tunnel = Tunnel(hosts, port, fp)
            try {
                val body = JSONObject().put("code", code).put("name", Build.MODEL ?: "내 폰").toString()
                    .toRequestBody("application/json".toMediaType())
                val res = http.newCall(Request.Builder().url("${tunnel.base}/api/pair").post(body).build()).execute()
                val json = JSONObject(res.body?.string().orEmpty().ifEmpty { "{}" })
                if (!res.isSuccessful) throw IllegalStateException(json.optString("error", "연결에 실패했습니다 (${res.code})"))
                val newPc = Pc(hosts, port, fp, json.getString("token"), json.optString("pcName", "PC"))
                Prefs.save(this, newPc)
                Link.reset()
                runOnUiThread {
                    pc = newPc
                    startMain()
                    Toast.makeText(this, "${newPc.name}에 연결되었습니다", Toast.LENGTH_SHORT).show()
                }
            } catch (e: Exception) {
                val msg = when {
                    e is IllegalStateException -> e.message
                    e.cause is java.security.cert.CertificateException || e is javax.net.ssl.SSLException ->
                        "보안 확인에 실패했습니다. PC의 보안코드가 다릅니다. 연결하지 않았습니다."
                    else -> "PC에 접속할 수 없습니다. 같은 Wi-Fi(또는 Tailscale)에 있는지, PC 방화벽이 MyLink를 허용했는지 확인해 주세요."
                }
                runOnUiThread { alert(msg ?: "연결에 실패했습니다") }
            } finally {
                tunnel.close()
                runOnUiThread { busy.visibility = View.INVISIBLE }
            }
        }
    }

    /** Without a QR there is no fingerprint to pin, so the user compares the short code by eye. */
    private fun manualDialog() {
        val addr = EditText(this).apply { hint = "PC 주소 (예: 192.168.0.10:8443)"; inputType = InputType.TYPE_TEXT_VARIATION_URI }
        val code = EditText(this).apply { hint = "연결 코드 8자리"; inputType = InputType.TYPE_CLASS_NUMBER }
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            val pad = (20 * resources.displayMetrics.density).toInt()
            setPadding(pad, pad / 2, pad, 0)
            addView(addr); addView(code)
        }
        AlertDialog.Builder(this).setTitle("직접 입력").setView(box)
            .setPositiveButton("다음") { _, _ ->
                val parts = addr.text.toString().trim().split(":")
                val host = parts[0]
                val port = parts.getOrNull(1)?.toIntOrNull() ?: 8443
                val c = code.text.toString().filter { it.isDigit() }
                if (host.isEmpty() || c.length != 8) {
                    alert("주소와 8자리 코드를 확인해 주세요.")
                    return@setPositiveButton
                }
                busy.visibility = View.VISIBLE
                thread {
                    val probe = Tunnel(listOf(host), port, null)
                    val seen = try {
                        probe.dial().close()
                        probe.trust.seen
                    } catch (e: Exception) {
                        null
                    } finally {
                        probe.close()
                    }
                    runOnUiThread {
                        busy.visibility = View.INVISIBLE
                        if (seen == null) {
                            alert("PC에 접속할 수 없습니다. 주소를 확인해 주세요.")
                        } else {
                            AlertDialog.Builder(this).setTitle("보안코드 확인")
                                .setMessage("PC 화면의 보안코드가 아래와 같을 때만 연결하세요.\n\n${seen.take(8).uppercase()}")
                                .setPositiveButton("같습니다") { _, _ -> pair(listOf(host), port, seen, c) }
                                .setNegativeButton("다릅니다", null).show()
                        }
                    }
                }
            }.setNegativeButton("취소", null).show()
    }

    private fun showPair() {
        mainPanel.visibility = View.GONE
        pairPanel.visibility = View.VISIBLE
        requestedOrientation = ActivityInfo.SCREEN_ORIENTATION_UNSPECIFIED
        window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
    }

    // ---------------------------------------------------------------- main UI

    private fun base() = Link.tunnel(pc!!).base

    private fun setupWeb() {
        web.settings.javaScriptEnabled = true
        web.settings.domStorageEnabled = true
        web.settings.setSupportZoom(false)
        web.settings.allowFileAccess = false
        web.settings.allowContentAccess = false
        web.webViewClient = object : WebViewClient() {
            // The WebView only ever shows the PC's own UI; anything else is refused.
            override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest) =
                pc == null || !request.url.toString().startsWith(base())

            override fun onPageStarted(view: WebView, url: String?, favicon: android.graphics.Bitmap?) {
                loadFailed = false
            }

            override fun onReceivedError(view: WebView, request: WebResourceRequest, error: WebResourceError) {
                if (request.isForMainFrame) {
                    loadFailed = true
                    offline.visibility = View.VISIBLE
                }
            }

            override fun onPageFinished(view: WebView, url: String?) {
                if (!loadFailed) offline.visibility = View.GONE
            }
        }
        web.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(view: WebView, callback: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
                fileCallback?.onReceiveValue(null)
                fileCallback = callback
                val pick = Intent(Intent.ACTION_GET_CONTENT).addCategory(Intent.CATEGORY_OPENABLE)
                    .setType("*/*").putExtra(Intent.EXTRA_ALLOW_MULTIPLE, true)
                @Suppress("DEPRECATION")
                startActivityForResult(Intent.createChooser(pick, "PC로 보낼 파일"), REQ_PICK)
                return true
            }
        }
        web.addJavascriptInterface(Bridge(), "MyLinkApp")
        web.setDownloadListener { url, _, _, _, _ -> download(url) }
    }

    private fun startMain() {
        val p = pc ?: return
        pairPanel.visibility = View.GONE
        mainPanel.visibility = View.VISIBLE
        title.text = p.name
        window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        reload()
        PhoneService.sync(this)
    }

    private fun reload() {
        val p = pc ?: return
        val base = base()
        val cookies = CookieManager.getInstance()
        cookies.setAcceptCookie(true)
        cookies.setCookie(base, "mylink_token=${p.token}; Path=/; HttpOnly; SameSite=Strict")
        web.loadUrl("$base/")
        syncHosts()
    }

    /**
     * Learn the PC's current addresses while we can reach it. After Tailscale is
     * installed (or the home router hands out a new address) the phone picks the
     * change up on its own, so it keeps working away from home without re-pairing.
     */
    private fun syncHosts() {
        val p = pc ?: return
        thread {
            try {
                val res = http.newCall(Request.Builder().url("${base()}/api/whoami").header("Authorization", "Bearer ${p.token}").build()).execute()
                if (!res.isSuccessful) return@thread
                val arr = JSONObject(res.body?.string().orEmpty()).optJSONArray("hosts") ?: return@thread
                val fresh = (0 until arr.length()).map { arr.getString(it) }.filter { it.isNotBlank() }
                if (fresh.isEmpty()) return@thread
                // Current addresses first, then older ones we knew (a Tailscale address stays valid even if it is briefly off).
                val merged = (fresh + p.hosts).distinct().take(8)
                if (merged == p.hosts) return@thread
                val updated = p.copy(hosts = merged)
                Prefs.save(this, updated)
                runOnUiThread {
                    if (pc?.token == p.token) {
                        pc = updated
                        Link.tunnel(updated)
                    }
                }
            } catch (e: Exception) {
                // not reachable right now; try again next time the app opens
            }
        }
    }

    private fun settingsMenu() {
        val sharing = Prefs.shareEnabled(this)
        val items = arrayOf(
            if (sharing) "PC에서 내 폰 파일 사용: 켜짐 (끄기)" else "PC에서 내 폰 파일 사용: 꺼짐 (켜기)",
            "새로 고침",
            "이 PC와 연결 해제",
        )
        AlertDialog.Builder(this).setTitle(pc?.name ?: "MyLink").setItems(items) { _, which ->
            when (which) {
                0 -> setSharing(!sharing)
                1 -> reload()
                2 -> AlertDialog.Builder(this)
                    .setMessage("이 폰에 저장된 연결 정보를 지웁니다. PC의 MyLink 관리 화면에서도 이 기기를 '해제'해 주세요.")
                    .setPositiveButton("연결 해제") { _, _ -> unpair() }.setNegativeButton("취소", null).show()
            }
        }.show()
    }

    private fun setSharing(on: Boolean) {
        if (on && !Environment.isExternalStorageManager()) {
            AlertDialog.Builder(this)
                .setMessage("PC에서 폰의 파일을 보고 정리하려면 '모든 파일에 대한 접근'을 허용해야 합니다. 다음 화면에서 MyLink를 허용한 뒤 돌아와 다시 켜 주세요.")
                .setPositiveButton("설정 열기") { _, _ ->
                    try {
                        startActivity(Intent(Settings.ACTION_MANAGE_APP_ALL_FILES_ACCESS_PERMISSION, Uri.parse("package:$packageName")))
                    } catch (e: Exception) {
                        startActivity(Intent(Settings.ACTION_MANAGE_ALL_FILES_ACCESS_PERMISSION))
                    }
                }.setNegativeButton("취소", null).show()
            return
        }
        if (on && Build.VERSION.SDK_INT >= 33 &&
            checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS) != PackageManager.PERMISSION_GRANTED
        ) {
            requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), 0)
        }
        Prefs.setShareEnabled(this, on)
        PhoneService.sync(this)
        Toast.makeText(this, if (on) "PC에서 내 폰 파일을 사용할 수 있습니다" else "폰 파일 공유를 껐습니다", Toast.LENGTH_SHORT).show()
    }

    private fun unpair() {
        Prefs.clear(this)
        PhoneService.sync(this)
        Link.reset()
        CookieManager.getInstance().removeAllCookies(null)
        web.loadUrl("about:blank")
        pc = null
        showPair()
    }

    // ---------------------------------------------------------------- downloads (PC -> phone)

    private fun download(url: String) {
        val p = pc ?: return
        if (!url.startsWith(base())) return
        Toast.makeText(this, "내려받는 중…", Toast.LENGTH_SHORT).show()
        thread {
            try {
                val res = http.newCall(Request.Builder().url(url).header("Authorization", "Bearer ${p.token}").build()).execute()
                if (!res.isSuccessful) throw IllegalStateException("내려받기 실패 (${res.code})")
                val name = Regex("filename\\*=UTF-8''(.+)$").find(res.header("Content-Disposition").orEmpty())
                    ?.groupValues?.get(1)?.let { URLDecoder.decode(it.replace("+", "%2B"), "UTF-8") }
                    ?.replace('/', '_') ?: "download"
                val values = ContentValues().apply {
                    put(MediaStore.Downloads.DISPLAY_NAME, name)
                    put(MediaStore.Downloads.RELATIVE_PATH, Environment.DIRECTORY_DOWNLOADS + "/MyLink")
                    put(MediaStore.Downloads.IS_PENDING, 1)
                }
                val uri = contentResolver.insert(MediaStore.Downloads.EXTERNAL_CONTENT_URI, values)
                    ?: throw IllegalStateException("저장 위치를 만들 수 없습니다")
                try {
                    contentResolver.openOutputStream(uri)!!.use { out -> res.body!!.byteStream().copyTo(out, 64 * 1024) }
                } catch (e: Exception) {
                    contentResolver.delete(uri, null, null)
                    throw e
                }
                contentResolver.update(uri, ContentValues().apply { put(MediaStore.Downloads.IS_PENDING, 0) }, null, null)
                val mime = contentResolver.getType(uri) ?: "*/*"
                runOnUiThread { downloaded(name, uri, mime) }
            } catch (e: Exception) {
                runOnUiThread { alert(e.message ?: "내려받기에 실패했습니다") }
            }
        }
    }

    private fun downloaded(name: String, uri: Uri, mime: String) {
        if (isFinishing) return
        AlertDialog.Builder(this).setTitle("폰에 저장했습니다")
            .setMessage("$name\n다운로드/MyLink 폴더")
            .setPositiveButton("열기") { _, _ ->
                launch(Intent(Intent.ACTION_VIEW).setDataAndType(uri, mime).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION))
            }
            .setNeutralButton("공유") { _, _ ->
                launch(Intent.createChooser(
                    Intent(Intent.ACTION_SEND).setType(mime).putExtra(Intent.EXTRA_STREAM, uri).addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION), name))
            }
            .setNegativeButton("닫기", null).show()
    }

    private fun launch(i: Intent) {
        try {
            startActivity(i)
        } catch (e: Exception) {
            Toast.makeText(this, "이 파일을 열 수 있는 앱이 없습니다", Toast.LENGTH_SHORT).show()
        }
    }

    // ---------------------------------------------------------------- results

    @Deprecated("Deprecated in Java")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        if (requestCode == REQ_PICK) {
            val uris = ArrayList<Uri>()
            if (resultCode == Activity.RESULT_OK && data != null) {
                data.clipData?.let { clip -> for (i in 0 until clip.itemCount) uris += clip.getItemAt(i).uri }
                if (uris.isEmpty()) data.data?.let { uris += it }
            }
            fileCallback?.onReceiveValue(if (uris.isEmpty()) null else uris.toTypedArray())
            fileCallback = null
            return
        }
        val scan = IntentIntegrator.parseActivityResult(requestCode, resultCode, data)
        if (scan != null) {
            scan.contents?.let { pairFromUri(Uri.parse(it)) }
            return
        }
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
    }

    private fun alert(msg: String) {
        if (!isFinishing) AlertDialog.Builder(this).setMessage(msg).setPositiveButton("확인", null).show()
    }

    companion object {
        private const val REQ_PICK = 7001
    }
}
