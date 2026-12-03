package app.mylink

import android.content.Context
import android.security.keystore.KeyGenParameterSpec
import android.security.keystore.KeyProperties
import android.util.Base64
import java.security.KeyStore
import javax.crypto.Cipher
import javax.crypto.KeyGenerator
import javax.crypto.SecretKey
import javax.crypto.spec.GCMParameterSpec

/** The single paired PC. The access token is encrypted with a hardware-backed Keystore key. */
data class Pc(val hosts: List<String>, val port: Int, val fp: String, val token: String, val name: String)

object Prefs {
    private const val ALIAS = "mylink-token"

    private fun sp(c: Context) = c.getSharedPreferences("mylink", Context.MODE_PRIVATE)

    private fun key(): SecretKey {
        val ks = KeyStore.getInstance("AndroidKeyStore").apply { load(null) }
        (ks.getKey(ALIAS, null) as? SecretKey)?.let { return it }
        val gen = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore")
        gen.init(
            KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT or KeyProperties.PURPOSE_DECRYPT)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .build()
        )
        return gen.generateKey()
    }

    private fun seal(plain: String): String {
        val c = Cipher.getInstance("AES/GCM/NoPadding").apply { init(Cipher.ENCRYPT_MODE, key()) }
        return Base64.encodeToString(c.iv + c.doFinal(plain.toByteArray()), Base64.NO_WRAP)
    }

    private fun open(sealed: String): String? = try {
        val raw = Base64.decode(sealed, Base64.NO_WRAP)
        val c = Cipher.getInstance("AES/GCM/NoPadding")
        c.init(Cipher.DECRYPT_MODE, key(), GCMParameterSpec(128, raw, 0, 12))
        String(c.doFinal(raw, 12, raw.size - 12))
    } catch (e: Exception) {
        null
    }

    fun save(c: Context, pc: Pc) {
        sp(c).edit()
            .putString("hosts", pc.hosts.joinToString(","))
            .putInt("port", pc.port)
            .putString("fp", pc.fp)
            .putString("token", seal(pc.token))
            .putString("name", pc.name)
            .apply()
    }

    fun load(c: Context): Pc? {
        val s = sp(c)
        val token = s.getString("token", null)?.let { open(it) } ?: return null
        val hosts = s.getString("hosts", "")!!.split(",").filter { it.isNotBlank() }
        val fp = s.getString("fp", "")!!
        if (hosts.isEmpty() || fp.isEmpty()) return null
        return Pc(hosts, s.getInt("port", 8443), fp, token, s.getString("name", "PC")!!)
    }

    fun clear(c: Context) {
        sp(c).edit().clear().apply()
    }

    fun shareEnabled(c: Context) = sp(c).getBoolean("share", false)
    fun setShareEnabled(c: Context, v: Boolean) = sp(c).edit().putBoolean("share", v).apply()
}
