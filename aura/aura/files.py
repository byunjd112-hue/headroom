"""PC 자료 색인·검색.

사용자가 직접 지정한 폴더만 색인한다 (AI가 스스로 폴더를 추가할 수 없음).
- 지원: 텍스트류(.txt .md .csv .json .py .js .html .log 등), .docx, .xlsx, .pptx, .pdf(pypdf 설치 시)
- 비밀 파일(.env, 키, 인증서, .ssh 등)과 숨김 폴더·node_modules는 제외
- 백그라운드에서 주기적으로 변경분만 다시 색인 (실시간에 가깝게 유지)
- 한국어 부분일치를 위해 SQLite FTS5 trigram 토크나이저 사용
"""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import threading
import time
import zipfile
from pathlib import Path

from .db import DB, new_id

log = logging.getLogger("aura.files")

TEXT_EXT = {
    ".txt", ".md", ".markdown", ".csv", ".tsv", ".json", ".yaml", ".yml", ".toml", ".ini", ".log",
    ".py", ".js", ".ts", ".tsx", ".jsx", ".java", ".kt", ".c", ".cpp", ".h", ".cs", ".go", ".rs",
    ".rb", ".php", ".sql", ".sh", ".ps1", ".bat", ".html", ".htm", ".css", ".xml", ".rtf", ".tex",
}
DOC_EXT = {".docx", ".xlsx", ".pptx", ".pdf"}
SKIP_DIRS = {"node_modules", "__pycache__", ".git", "venv", ".venv", "AppData", "$RECYCLE.BIN", "Library"}
SECRET_RE = re.compile(
    r"(^\.env|\.pem$|\.key$|\.p12$|\.pfx$|\.kdbx$|id_rsa|id_ed25519|password|passwd|credential|secret|wallet)",
    re.I,
)
MAX_BYTES = 5 * 1024 * 1024
MAX_CHARS = 200_000

SCHEMA = """
CREATE TABLE IF NOT EXISTS index_roots (id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, created REAL NOT NULL,
    last_scan REAL, files INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS file_meta (path TEXT PRIMARY KEY, root_id TEXT NOT NULL, mtime REAL NOT NULL, size INTEGER NOT NULL);
CREATE VIRTUAL TABLE IF NOT EXISTS file_fts USING fts5(path UNINDEXED, name, content, tokenize='trigram');
"""


def _xml_text(data: bytes) -> str:
    return re.sub(r"<[^>]+>", " ", data.decode("utf-8", "ignore"))


def extract_text(p: Path) -> str:
    ext = p.suffix.lower()
    if ext in TEXT_EXT:
        raw = p.read_bytes()[:MAX_BYTES]
        for enc in ("utf-8", "cp949", "utf-16"):
            try:
                return raw.decode(enc)
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", "ignore")
    if ext in (".docx", ".xlsx", ".pptx"):
        with zipfile.ZipFile(p) as z:
            names = [n for n in z.namelist() if n.endswith(".xml") and (
                n.startswith("word/document") or n == "xl/sharedStrings.xml" or n.startswith("ppt/slides/slide"))]
            return " ".join(_xml_text(z.read(n)) for n in names)
    if ext == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError:
            return ""
        reader = PdfReader(str(p))
        return "\n".join((pg.extract_text() or "") for pg in reader.pages[:200])
    return ""


class FileIndex:
    def __init__(self, db: DB):
        self.db = db
        with db._lock:
            db.conn.executescript(SCHEMA)
            db.conn.commit()
        self._scan_lock = threading.Lock()
        self._stop = threading.Event()

    # ---- 폴더 관리 (사용자만) ----
    def add_root(self, path: str) -> str:
        p = Path(path).expanduser().resolve()
        if not p.is_dir():
            raise ValueError(f"폴더가 없습니다: {p}")
        if p == Path(p.anchor) or p == Path.home():
            raise ValueError("드라이브 전체나 홈 폴더 전체는 색인할 수 없습니다. 하위 폴더(문서 등)를 지정하세요.")
        rid = new_id()
        try:
            self.db.execute("INSERT INTO index_roots (id, path, created) VALUES (?,?,?)", (rid, str(p), time.time()))
        except sqlite3.IntegrityError:
            raise ValueError("이미 등록된 폴더입니다")
        self.db.audit("user", "index.root_added", {"path": str(p)})
        threading.Thread(target=self.scan, kwargs={"wait": False}, daemon=True).start()
        return rid

    def remove_root(self, rid: str) -> None:
        with self._scan_lock:
            rows = self.db.query("SELECT path FROM file_meta WHERE root_id=?", (rid,))
            for r in rows:
                self.db.execute("DELETE FROM file_fts WHERE path=?", (r["path"],))
            self.db.execute("DELETE FROM file_meta WHERE root_id=?", (rid,))
            self.db.execute("DELETE FROM index_roots WHERE id=?", (rid,))
        self.db.audit("user", "index.root_removed", {"id": rid})

    def roots(self) -> list[dict]:
        return self.db.query("SELECT * FROM index_roots ORDER BY path")

    def is_allowed(self, path: str) -> Path | None:
        """경로가 색인 폴더 안에 있고 비밀 파일이 아닐 때만 허용 (경로 우회 방지)."""
        try:
            p = Path(path).expanduser().resolve()
        except (OSError, RuntimeError):
            return None
        if SECRET_RE.search(p.name):
            return None
        for r in self.roots():
            root = Path(r["path"])
            if p == root or root in p.parents:
                return p
        return None

    # ---- 색인 ----
    def scan(self, wait: bool = True) -> dict:
        if not self._scan_lock.acquire(blocking=wait):
            return {"skipped": True}
        try:
            stats = {"indexed": 0, "removed": 0}
            for r in self.roots():
                stats_r = self._scan_root(r)
                stats["indexed"] += stats_r["indexed"]
                stats["removed"] += stats_r["removed"]
            return stats
        finally:
            self._scan_lock.release()

    def _scan_root(self, r: dict) -> dict:
        root = Path(r["path"])
        known = {m["path"]: m for m in self.db.query("SELECT * FROM file_meta WHERE root_id=?", (r["id"],))}
        seen, indexed = set(), 0
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith(".") and d not in SKIP_DIRS]
            for fn in filenames:
                if fn.startswith(".") or SECRET_RE.search(fn):
                    continue
                p = Path(dirpath) / fn
                if p.suffix.lower() not in TEXT_EXT | DOC_EXT:
                    continue
                try:
                    st = p.stat()
                except OSError:
                    continue
                if st.st_size > MAX_BYTES * 4:
                    continue
                key = str(p)
                seen.add(key)
                old = known.get(key)
                if old and old["mtime"] == st.st_mtime and old["size"] == st.st_size:
                    continue
                try:
                    text = extract_text(p)[:MAX_CHARS]
                except Exception:
                    text = ""
                self.db.execute("DELETE FROM file_fts WHERE path=?", (key,))
                self.db.execute("INSERT INTO file_fts (path, name, content) VALUES (?,?,?)", (key, fn, text))
                self.db.execute(
                    "INSERT OR REPLACE INTO file_meta (path, root_id, mtime, size) VALUES (?,?,?,?)",
                    (key, r["id"], st.st_mtime, st.st_size),
                )
                indexed += 1
        removed = 0
        for key in set(known) - seen:
            self.db.execute("DELETE FROM file_fts WHERE path=?", (key,))
            self.db.execute("DELETE FROM file_meta WHERE path=?", (key,))
            removed += 1
        self.db.execute("UPDATE index_roots SET last_scan=?, files=? WHERE id=?", (time.time(), len(seen), r["id"]))
        return {"indexed": indexed, "removed": removed}

    def start_background(self, interval: float = 300) -> None:
        def run():
            while not self._stop.is_set():
                try:
                    self.scan(wait=False)
                except Exception:
                    log.exception("index scan failed")
                self._stop.wait(interval)

        threading.Thread(target=run, name="aura-indexer", daemon=True).start()

    def stop(self) -> None:
        self._stop.set()

    # ---- 검색 ----
    def search(self, query: str, limit: int = 15) -> list[dict]:
        terms = [t for t in re.split(r"\s+", query.strip()) if t]
        if not terms:
            return []
        long_terms = [t for t in terms if len(t) >= 3]
        short_terms = [t for t in terms if len(t) < 3]
        where, params = [], []
        if long_terms:
            where.append("file_fts MATCH ?")
            params.append(" AND ".join('"' + t.replace('"', '""') + '"' for t in long_terms))
        for t in short_terms:  # trigram은 3글자 이상만 색인 → 짧은 단어는 LIKE로 보완
            where.append("(content LIKE ? OR name LIKE ?)")
            params += [f"%{t}%", f"%{t}%"]
        sql = (f"SELECT path, name, snippet(file_fts, 2, '«', '»', '…', 12) AS snip, content FROM file_fts "
               f"WHERE {' AND '.join(where)} LIMIT ?")
        rows = self.db.query(sql, (*params, limit))
        out = []
        for r in rows:
            snip = r["snip"]
            if not long_terms:  # LIKE 검색은 snippet이 없으므로 직접 만든다
                c = r["content"]
                i = c.find(short_terms[0])
                snip = c[max(0, i - 60): i + 60] if i >= 0 else c[:120]
            out.append({"path": r["path"], "name": r["name"], "snippet": re.sub(r"\s+", " ", snip)})
        return out

    def stats(self) -> dict:
        return {"roots": self.roots(), "files": self.db.one("SELECT COUNT(*) n FROM file_meta")["n"]}
