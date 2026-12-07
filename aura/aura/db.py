"""SQLite 저장소: 대화, 기억(학습), 승인 대기열, 자동화, 장치, 감사 로그."""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS tokens (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,
    created REAL NOT NULL, last_used REAL, revoked INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pairing_codes (
    code_hash TEXT PRIMARY KEY, expires REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY, title TEXT, messages TEXT NOT NULL DEFAULT '[]',
    pending TEXT, updated REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS memories (
    id TEXT PRIMARY KEY, kind TEXT NOT NULL, content TEXT NOT NULL,
    importance INTEGER NOT NULL DEFAULT 3, created REAL NOT NULL, hits INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS feedback (
    id TEXT PRIMARY KEY, conversation_id TEXT, rating INTEGER NOT NULL,
    note TEXT, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL, tool_use_id TEXT NOT NULL,
    tool TEXT NOT NULL, input TEXT NOT NULL, reason TEXT, status TEXT NOT NULL,
    created REAL NOT NULL, decided REAL
);
CREATE TABLE IF NOT EXISTS automations (
    id TEXT PRIMARY KEY, name TEXT NOT NULL, schedule TEXT NOT NULL, prompt TEXT NOT NULL,
    enabled INTEGER NOT NULL DEFAULT 1, last_run REAL, next_run REAL, last_result TEXT
);
CREATE TABLE IF NOT EXISTS devices (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, kind TEXT NOT NULL,
    config TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS skills (
    id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, description TEXT NOT NULL,
    spec TEXT NOT NULL, status TEXT NOT NULL, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS audit (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, actor TEXT NOT NULL,
    action TEXT NOT NULL, detail TEXT
);
CREATE TABLE IF NOT EXISTS kv (
    key TEXT PRIMARY KEY, value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS push_subscriptions (
    endpoint TEXT PRIMARY KEY, data TEXT NOT NULL, device TEXT, created REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, body TEXT, created REAL NOT NULL,
    read INTEGER NOT NULL DEFAULT 0
);
"""


def new_id() -> str:
    return uuid.uuid4().hex[:16]


class DB:
    def __init__(self, path: Path | str):
        self._lock = threading.RLock()
        self.listeners: list = []  # notify() 시 호출 (푸시 알림 등)
        self.conn = sqlite3.connect(str(path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    # ---- 저수준 ----
    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self.conn.execute(sql, params)
            self.conn.commit()
            return cur

    def query(self, sql: str, params: tuple = ()) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def one(self, sql: str, params: tuple = ()) -> dict[str, Any] | None:
        rows = self.query(sql, params)
        return rows[0] if rows else None

    # ---- 감사 로그 ----
    def audit(self, actor: str, action: str, detail: Any = None) -> None:
        if detail is not None and not isinstance(detail, str):
            detail = json.dumps(detail, ensure_ascii=False)[:4000]
        self.execute(
            "INSERT INTO audit (ts, actor, action, detail) VALUES (?,?,?,?)",
            (time.time(), actor, action, detail),
        )

    # ---- 대화 ----
    def get_conversation(self, cid: str) -> dict[str, Any] | None:
        row = self.one("SELECT * FROM conversations WHERE id=?", (cid,))
        if row:
            row["messages"] = json.loads(row["messages"])
            row["pending"] = json.loads(row["pending"]) if row["pending"] else None
        return row

    def save_conversation(
        self, cid: str, messages: list, pending: dict | None = None, title: str | None = None
    ) -> None:
        existing = self.one("SELECT title FROM conversations WHERE id=?", (cid,))
        title = title or (existing["title"] if existing else None)
        self.execute(
            "INSERT INTO conversations (id, title, messages, pending, updated) VALUES (?,?,?,?,?) "
            "ON CONFLICT(id) DO UPDATE SET title=excluded.title, messages=excluded.messages, "
            "pending=excluded.pending, updated=excluded.updated",
            (
                cid,
                title,
                json.dumps(messages, ensure_ascii=False),
                json.dumps(pending, ensure_ascii=False) if pending else None,
                time.time(),
            ),
        )

    # ---- 알림 ----
    def notify(self, title: str, body: str = "") -> str:
        nid = new_id()
        self.execute(
            "INSERT INTO notifications (id, title, body, created) VALUES (?,?,?,?)",
            (nid, title, body, time.time()),
        )
        for fn in self.listeners:
            try:
                fn(title, body)
            except Exception:
                pass
        return nid

    # ---- 키-값 (연동 토큰 등) ----
    def kv_get(self, key: str) -> str | None:
        row = self.one("SELECT value FROM kv WHERE key=?", (key,))
        return row["value"] if row else None

    def kv_set(self, key: str, value: str) -> None:
        self.execute("INSERT OR REPLACE INTO kv (key, value) VALUES (?,?)", (key, value))

    def kv_delete(self, key: str) -> None:
        self.execute("DELETE FROM kv WHERE key=?", (key,))
