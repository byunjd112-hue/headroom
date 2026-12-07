"""보안: 기기별 접근 토큰, 일회용 페어링 코드, 속도 제한, 외부 접근 허용목록."""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import secrets
import socket
import time
from collections import defaultdict, deque
from urllib.parse import urlparse

from .db import DB, new_id


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def issue_token(db: DB, name: str) -> str:
    """새 기기용 토큰 발급. 평문은 한 번만 반환되고 DB에는 해시만 저장된다."""
    token = "aura_" + secrets.token_urlsafe(32)
    db.execute(
        "INSERT INTO tokens (id, name, token_hash, created) VALUES (?,?,?,?)",
        (new_id(), name, _hash(token), time.time()),
    )
    db.audit("system", "token.issued", {"name": name})
    return token


def verify_token(db: DB, token: str | None) -> dict | None:
    if not token:
        return None
    h = _hash(token)
    for row in db.query("SELECT * FROM tokens WHERE revoked=0"):
        if hmac.compare_digest(row["token_hash"], h):
            db.execute("UPDATE tokens SET last_used=? WHERE id=?", (time.time(), row["id"]))
            return row
    return None


def create_pairing_code(db: DB, ttl: int = 300) -> str:
    """휴대폰 등 새 기기 연결용 6자리 일회용 코드 (기본 5분 유효)."""
    code = f"{secrets.randbelow(10**6):06d}"
    db.execute("DELETE FROM pairing_codes WHERE expires < ?", (time.time(),))
    db.execute(
        "INSERT OR REPLACE INTO pairing_codes (code_hash, expires) VALUES (?,?)",
        (_hash(code), time.time() + ttl),
    )
    db.audit("user", "pairing.code_created")
    return code


def redeem_pairing_code(db: DB, code: str, device_name: str) -> str | None:
    row = db.one(
        "SELECT * FROM pairing_codes WHERE code_hash=? AND expires>=?", (_hash(code), time.time())
    )
    if not row:
        db.audit("anonymous", "pairing.failed", {"device": device_name})
        return None
    db.execute("DELETE FROM pairing_codes WHERE code_hash=?", (row["code_hash"],))
    return issue_token(db, device_name)


class RateLimiter:
    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self.hits: dict[str, deque] = defaultdict(deque)

    def allow(self, key: str) -> bool:
        now = time.time()
        q = self.hits[key]
        while q and now - q[0] > 60:
            q.popleft()
        if len(q) >= self.per_minute:
            return False
        q.append(now)
        return True


def host_of(url: str) -> str:
    return (urlparse(url).hostname or "").lower()


def is_allowlisted(url: str, allowlist: list[str]) -> bool:
    host = host_of(url)
    return any(host == d or host.endswith("." + d) for d in allowlist)


def is_private_target(url: str) -> bool:
    """SSRF 방지: 내부망/루프백 주소로의 요청인지 확인."""
    host = host_of(url)
    if not host:
        return True
    try:
        infos = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved:
            return True
    return False


SECRET_HINTS = ("password", "passwd", "secret", "api_key", "apikey", "token", "비밀번호")


def redact(text: str) -> str:
    """감사 로그에 비밀값이 남지 않도록 간단히 가린다."""
    low = text.lower()
    if any(h in low for h in SECRET_HINTS):
        return "[민감정보 포함 — 가려짐]"
    return text
