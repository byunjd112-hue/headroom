package app.mylink

import java.io.InputStream
import java.io.OutputStream
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.ServerSocket
import java.net.Socket
import java.security.MessageDigest
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLSocket
import javax.net.ssl.X509TrustManager
import kotlin.concurrent.thread

fun sha256Hex(bytes: ByteArray): String =
    MessageDigest.getInstance("SHA-256").digest(bytes).joinToString("") { "%02x".format(it) }

/**
 * Trusts exactly one certificate: the one whose fingerprint was read from the
 * PC's QR code at pairing time. Public CAs are irrelevant here, so nobody on
 * the network path — router, hotspot, ISP — can impersonate the PC.
 */
class PinnedTrust(private val fp: String?) : X509TrustManager {
    @Volatile
    var seen: String? = null

    override fun checkServerTrusted(chain: Array<X509Certificate>, authType: String) {
        val got = sha256Hex(chain[0].encoded)
        seen = got
        if (fp != null && !MessageDigest.isEqual(got.toByteArray(), fp.lowercase().toByteArray())) {
            throw CertificateException("PC 인증서가 연결할 때와 다릅니다")
        }
    }

    override fun checkClientTrusted(chain: Array<X509Certificate>, authType: String) =
        throw CertificateException("unsupported")

    override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
}

/**
 * Loopback-to-PC tunnel. Everything in the app (WebView, uploads, the phone
 * file service) talks plain HTTP to 127.0.0.1:[port]; the tunnel forwards each
 * connection to the PC inside TLS 1.3 with the pinned certificate. Keeping TLS
 * in this one place means the WebView never has to be taught to accept a
 * self-signed certificate.
 */
class Tunnel(hosts: List<String>, private val pcPort: Int, private val fp: String?) {
    /** Candidate addresses (home Wi-Fi, Tailscale…); refreshed from the PC whenever we are connected. */
    @Volatile
    var hosts: List<String> = hosts

    private val server = ServerSocket(0, 50, InetAddress.getByName("127.0.0.1"))
    val port: Int get() = server.localPort
    val base: String get() = "http://127.0.0.1:$port"
    val trust = PinnedTrust(fp)

    @Volatile
    private var good: String? = null

    @Volatile
    private var closed = false

    init {
        thread(isDaemon = true, name = "mylink-tunnel") {
            while (!closed) {
                val local = try {
                    server.accept()
                } catch (e: Exception) {
                    break
                }
                thread(isDaemon = true) { serve(local) }
            }
        }
    }

    /** Opens a verified TLS connection to the PC, preferring the address that worked last. */
    fun dial(): SSLSocket {
        val ctx = SSLContext.getInstance("TLSv1.3").apply { init(null, arrayOf(trust), null) }
        val all = hosts
        val order = listOfNotNull(good?.takeIf { it in all }) + all.filter { it != good }
        var last: Exception? = null
        for (h in order) {
            try {
                val raw = Socket()
                raw.connect(InetSocketAddress(h, pcPort), 2500)
                raw.tcpNoDelay = true
                val ssl = ctx.socketFactory.createSocket(raw, h, pcPort, true) as SSLSocket
                ssl.soTimeout = 15000
                ssl.startHandshake()
                ssl.soTimeout = 0
                good = h
                return ssl
            } catch (e: Exception) {
                last = e
                if (e is javax.net.ssl.SSLException && e.cause is CertificateException) throw e
            }
        }
        throw last ?: IllegalStateException("주소 없음")
    }

    private fun serve(local: Socket) {
        val remote = try {
            dial()
        } catch (e: Exception) {
            runCatching { local.close() }
            return
        }
        local.tcpNoDelay = true
        val up = thread(isDaemon = true) { pump(local.getInputStream(), remote.outputStream) { remote.shutdownQuietly() } }
        pump(remote.inputStream, local.getOutputStream()) { runCatching { local.shutdownOutput() } }
        up.join()
        runCatching { local.close() }
        runCatching { remote.close() }
    }

    private fun SSLSocket.shutdownQuietly() {
        runCatching { close() }
    }

    private fun pump(src: InputStream, dst: OutputStream, onEnd: () -> Unit) {
        val buf = ByteArray(64 * 1024)
        try {
            while (true) {
                val n = src.read(buf)
                if (n < 0) break
                dst.write(buf, 0, n)
                dst.flush()
            }
        } catch (e: Exception) {
            // either side went away; fall through and close both
        } finally {
            onEnd()
        }
    }

    fun close() {
        closed = true
        runCatching { server.close() }
    }
}

/** App-wide tunnel to the paired PC, rebuilt whenever the pairing changes. */
object Link {
    private var tunnel: Tunnel? = null
    private var forPc: Pc? = null

    @Synchronized
    fun tunnel(pc: Pc): Tunnel {
        val old = forPc
        tunnel?.let {
            // Same PC with a refreshed address list: keep the tunnel (and its port) alive.
            if (old != null && old.fp == pc.fp && old.port == pc.port && old.token == pc.token) {
                it.hosts = pc.hosts
                forPc = pc
                return it
            }
            it.close()
        }
        return Tunnel(pc.hosts, pc.port, pc.fp).also { tunnel = it; forPc = pc }
    }

    @Synchronized
    fun reset() {
        tunnel?.close()
        tunnel = null
        forPc = null
    }
}
