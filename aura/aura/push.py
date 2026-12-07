"""푸시 알림: AURA 앱이 꺼져 있어도 휴대폰·PC로 알림을 보낸다.

두 가지 경로 (둘 다 선택 사항):
  1) Web Push — 브라우저/설치형 PWA. 내용은 종단간 암호화되어 브라우저 푸시 서비스를 거친다.
     `pip install 'aura-assistant[push]'` 필요, HTTPS(또는 localhost) 접속에서만 동작.
  2) ntfy — 안드로이드/아이폰 ntfy 앱 구독. 기본은 제목만 보내고 내용은 보내지 않는다
     (AURA_NTFY_DETAILS=1 로 내용 포함). 가능하면 ntfy 서버를 직접 운영하세요.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import threading
import time
from pathlib import Path

import httpx2 as httpx

from .db import DB

log = logging.getLogger("aura.push")


class Pusher:
    def __init__(self, db: DB, data_dir: Path):
        self.db = db
        self.key_path = data_dir / "vapid_private.pem"
        self.ntfy_topic = os.environ.get("AURA_NTFY_TOPIC")
        self.ntfy_server = os.environ.get("AURA_NTFY_SERVER", "https://ntfy.sh").rstrip("/")
        self.ntfy_details = os.environ.get("AURA_NTFY_DETAILS", "0") == "1"
        self.vapid_sub = os.environ.get("AURA_VAPID_SUB", "mailto:aura@example.com")
        self._public_key: str | None = None
        db.listeners.append(self.send_async)

    # ---- Web Push 키 ----
    @property
    def webpush_available(self) -> bool:
        try:
            import py_vapid  # noqa: F401
            import pywebpush  # noqa: F401
        except ImportError:
            return False
        return True

    def public_key(self) -> str | None:
        if not self.webpush_available:
            return None
        if self._public_key:
            return self._public_key
        from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
        from py_vapid import Vapid01

        if self.key_path.exists():
            v = Vapid01.from_file(str(self.key_path))
        else:
            v = Vapid01()
            v.generate_keys()
            v.save_key(str(self.key_path))
            os.chmod(self.key_path, 0o600)
        raw = v.public_key.public_bytes(Encoding.X962, PublicFormat.UncompressedPoint)
        self._public_key = base64.urlsafe_b64encode(raw).rstrip(b"=").decode()
        return self._public_key

    def subscribe(self, sub: dict, device: str) -> None:
        if not str(sub.get("endpoint", "")).startswith("https://"):
            raise ValueError("잘못된 구독 정보")
        self.db.execute(
            "INSERT OR REPLACE INTO push_subscriptions (endpoint, data, device, created) VALUES (?,?,?,?)",
            (sub["endpoint"], json.dumps(sub), device, time.time()),
        )

    # ---- 전송 ----
    def send_async(self, title: str, body: str) -> None:
        threading.Thread(target=self.send, args=(title, body), daemon=True).start()

    def send(self, title: str, body: str) -> None:
        if self.ntfy_topic:
            try:
                httpx.post(
                    f"{self.ntfy_server}/{self.ntfy_topic}",
                    content=(body if self.ntfy_details else "AURA 앱에서 확인하세요").encode(),
                    # 한글 제목은 RFC 2047 인코딩 (ntfy 지원)
                    headers={"Title": "=?UTF-8?B?" + base64.b64encode(f"AURA: {title}".encode()).decode() + "?=",
                             "Tags": "robot"},
                    timeout=10,
                )
            except Exception:
                log.warning("ntfy 전송 실패", exc_info=True)
        if self.webpush_available and self.key_path.exists():
            from pywebpush import WebPushException, webpush

            payload = json.dumps({"title": title, "body": body[:300]})
            for row in self.db.query("SELECT * FROM push_subscriptions"):
                try:
                    webpush(json.loads(row["data"]), payload, vapid_private_key=str(self.key_path),
                            vapid_claims={"sub": self.vapid_sub}, timeout=10)
                except WebPushException as e:
                    status = getattr(e.response, "status_code", None)
                    if status in (404, 410):  # 만료된 구독 정리
                        self.db.execute("DELETE FROM push_subscriptions WHERE endpoint=?", (row["endpoint"],))
                except Exception:
                    log.warning("web push 실패", exc_info=True)
