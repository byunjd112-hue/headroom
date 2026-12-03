package app.mylink

import android.os.Environment
import org.json.JSONArray
import org.json.JSONObject
import java.io.File
import java.io.IOException

/**
 * File operations the PC may request. Every path is canonicalised and must
 * stay inside the phone's shared storage; app-private and system areas are
 * unreachable even for a paired PC.
 */
object PhoneFiles {
    val root: File get() = Environment.getExternalStorageDirectory()

    class Refused(msg: String) : IOException(msg)

    fun resolve(path: String): File {
        val f = File(path).canonicalFile
        val r = root.canonicalFile
        if (f != r && !f.path.startsWith(r.path + File.separator)) throw Refused("폰 저장공간 밖의 경로입니다")
        return f
    }

    private fun checkName(name: String): String {
        if (name.isEmpty() || name == "." || name == ".." || name.contains('/') || name.contains('\u0000')) {
            throw Refused("이름이 올바르지 않습니다")
        }
        return name
    }

    private fun entry(name: String, f: File) = JSONObject()
        .put("name", name).put("path", f.path).put("dir", f.isDirectory)
        .put("size", if (f.isDirectory) 0 else f.length()).put("mtime", f.lastModified() / 1000)

    fun list(path: String): JSONObject {
        if (!Environment.isExternalStorageManager()) {
            throw Refused("폰 앱 설정에서 '모든 파일 접근'을 허용해 주세요")
        }
        val out = JSONObject()
        val entries = JSONArray()
        if (path.isEmpty()) {
            out.put("path", "").put("parent", "").put("title", "내 폰").put("isRoot", true)
            entries.put(entry("내장 저장공간", root))
            for ((label, dir) in listOf(
                "카메라 (DCIM)" to Environment.DIRECTORY_DCIM, "사진" to Environment.DIRECTORY_PICTURES,
                "다운로드" to Environment.DIRECTORY_DOWNLOADS, "문서" to Environment.DIRECTORY_DOCUMENTS,
                "동영상" to Environment.DIRECTORY_MOVIES, "음악" to Environment.DIRECTORY_MUSIC,
            )) {
                val f = File(root, dir)
                if (f.isDirectory) entries.put(entry(label, f))
            }
            return out.put("entries", entries)
        }
        val dir = resolve(path)
        val kids = dir.listFiles() ?: throw Refused("폴더를 열 수 없습니다")
        kids.sortWith(compareBy<File> { !it.isDirectory }.thenBy { it.name.lowercase() })
        for (k in kids) entries.put(entry(k.name, k))
        val parent = if (dir == root.canonicalFile) "" else dir.parent ?: ""
        return out.put("path", dir.path).put("parent", parent).put("title", dir.path).put("isRoot", false).put("entries", entries)
    }

    /** "a.jpg" -> "a (1).jpg" rather than overwriting. */
    fun unique(dir: File, name: String): File {
        var f = File(dir, name)
        if (!f.exists()) return f
        val dot = name.lastIndexOf('.')
        val base = if (dot > 0) name.substring(0, dot) else name
        val ext = if (dot > 0) name.substring(dot) else ""
        var i = 1
        while (true) {
            f = File(dir, "$base ($i)$ext")
            if (!f.exists()) return f
            i++
        }
    }

    fun target(dir: String, name: String): File = unique(resolve(dir), checkName(name))

    fun mkdir(args: JSONObject) {
        val f = File(resolve(args.getString("dir")), checkName(args.getString("name")))
        if (!f.mkdir()) throw Refused("폴더를 만들 수 없습니다")
    }

    fun rename(args: JSONObject) {
        val src = resolve(args.getString("path"))
        val dst = File(src.parentFile, checkName(args.getString("name")))
        if (dst.exists()) throw Refused("같은 이름이 이미 있습니다")
        if (!src.renameTo(dst)) throw Refused("이름을 바꿀 수 없습니다")
    }

    fun delete(args: JSONObject) {
        val paths = args.getJSONArray("paths")
        for (i in 0 until paths.length()) {
            val f = resolve(paths.getString(i))
            if (f == root.canonicalFile) throw Refused("삭제할 수 없는 경로입니다")
            if (!f.deleteRecursively()) throw Refused("'${f.name}' 삭제에 실패했습니다")
        }
    }

    fun moveOrCopy(args: JSONObject, move: Boolean): List<File> {
        val dest = resolve(args.getString("dest"))
        val paths = args.getJSONArray("paths")
        val changed = ArrayList<File>()
        for (i in 0 until paths.length()) {
            val src = resolve(paths.getString(i))
            if (dest == src || dest.path.startsWith(src.path + File.separator)) {
                throw Refused("'${src.name}'을(를) 자기 자신 안으로 옮길 수 없습니다")
            }
            if (move && src.parentFile == dest) continue
            val dst = unique(dest, src.name)
            if (move && src.renameTo(dst)) {
                changed += dst
                continue
            }
            if (!src.copyRecursively(dst)) throw Refused("'${src.name}' 복사에 실패했습니다")
            if (move && !src.deleteRecursively()) throw Refused("'${src.name}' 원본을 지우지 못했습니다")
            changed += dst
        }
        return changed
    }
}
