package app.mylink

import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Assume.assumeTrue
import org.junit.Test
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Runs the phone's TLS tunnel against a live PC agent. Skipped unless
 * MYLINK_TEST_FP / MYLINK_TEST_TOKEN (and optionally MYLINK_TEST_PORT) point at one:
 *   go run ./pc-agent -no-browser   # then pair once and export the values
 */
class TunnelTest {
    private val fp = System.getenv("MYLINK_TEST_FP")
    private val token = System.getenv("MYLINK_TEST_TOKEN")
    private val port = System.getenv("MYLINK_TEST_PORT")?.toInt() ?: 8443
    private val http = OkHttpClient.Builder().proxy(java.net.Proxy.NO_PROXY).build()

    @Test
    fun pinnedTunnelCarriesHttpAndWebSocket() {
        assumeTrue(fp != null && token != null)
        // First address is dead on purpose: the tunnel must fall through to the next one.
        val t = Tunnel(listOf("127.0.0.2", "127.0.0.1"), port, fp)
        try {
            val res = http.newCall(Request.Builder().url("${t.base}/api/whoami").header("Authorization", "Bearer $token").build()).execute()
            assertEquals(200, res.code)
            assertTrue(res.body!!.string().contains("\"role\":\"device\""))

            val opened = CountDownLatch(1)
            val ws = http.newWebSocket(
                Request.Builder().url(t.base.replaceFirst("http", "ws") + "/ws/phone").header("Authorization", "Bearer $token").build(),
                object : WebSocketListener() {
                    override fun onOpen(webSocket: WebSocket, response: Response) = opened.countDown()
                })
            assertTrue("websocket through tunnel", opened.await(5, TimeUnit.SECONDS))
            ws.cancel()
        } finally {
            t.close()
        }
    }

    @Test
    fun wrongFingerprintIsRefused() {
        assumeTrue(fp != null)
        val t = Tunnel(listOf("127.0.0.1"), port, "00".repeat(32))
        try {
            val failed = runCatching { t.dial() }.isFailure
            assertTrue("a PC presenting a different certificate must be rejected", failed)
        } finally {
            t.close()
        }
    }
}
