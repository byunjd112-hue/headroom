"""자동화 스케줄러: 등록된 작업을 정해진 시각에 AURA가 스스로 수행한다.
승인이 필요한 도구를 쓰려 하면 그 자리에서 멈추고 사용자에게 알림을 보낸다."""

from __future__ import annotations

import json
import logging
import os
import threading
import time
from datetime import datetime

from . import schedule as sched
from .brain import Brain, reflect

log = logging.getLogger("aura.automation")


class Scheduler:
    def __init__(self, brain: Brain, interval: float = 30.0):
        self.brain = brain
        self.db = brain.db
        self.interval = interval
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="aura-scheduler", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            try:
                self.tick()
            except Exception:  # 스케줄러는 절대 죽지 않는다
                log.exception("scheduler tick failed")

    def tick(self, now: float | None = None) -> list[str]:
        now = now or time.time()
        ran = []
        due = self.db.query(
            "SELECT * FROM automations WHERE enabled=1 AND next_run IS NOT NULL AND next_run<=?", (now,)
        )
        for a in due:
            ran.append(a["id"])
            self.run_one(a, now)
        self.maybe_reflect(now)
        self.maybe_check(now)
        return ran

    def maybe_check(self, now: float) -> None:
        """5분마다 막힌 곳 자동 점검 → 새 요청은 즉시 알림."""
        if now - getattr(self, "_last_check", 0) < 300:
            return
        self._last_check = now
        try:
            opened = self.brain.needs.run_checks(self.brain)
            if opened:
                self.db.notify("AURA가 도움이 필요해요", " / ".join(opened))
        except Exception:
            log.exception("needs check failed")

    def reflect_soon(self) -> bool:
        """👎 피드백 등으로 바로 배워야 할 때: 1시간에 한 번까지 즉시 성찰."""
        last = float(self.db.kv_get("last_reflect_attempt") or 0)
        if time.time() - last < 3600:
            return False
        self.db.kv_set("last_reflect_attempt", str(time.time()))

        def run():
            try:
                reflect(self.brain, window_hours=6)
            except Exception:
                log.exception("quick reflection failed")

        threading.Thread(target=run, daemon=True).start()
        return True

    def maybe_reflect(self, now: float) -> None:
        """하루 한 번 자기 성찰 (AURA_REFLECT=0 이면 끔)."""
        if os.environ.get("AURA_REFLECT", "1") == "0":
            return
        last = json.loads(self.db.kv_get("last_reflect") or "{}").get("at", 0)
        attempt = float(self.db.kv_get("last_reflect_attempt") or 0)
        period = float(os.environ.get("AURA_REFLECT_HOURS", "24")) * 3600
        if now - max(last, attempt) < period:
            return
        self.db.kv_set("last_reflect_attempt", str(now))
        try:
            reflect(self.brain)
        except Exception:
            log.exception("reflection failed")

    def run_one(self, a: dict, now: float | None = None) -> str:
        now = now or time.time()
        nxt = sched.next_run(a["schedule"], datetime.fromtimestamp(now)).timestamp()
        # 먼저 다음 실행 시각을 기록해 중복 실행을 막는다
        self.db.execute("UPDATE automations SET next_run=?, last_run=? WHERE id=?", (nxt, now, a["id"]))
        cid = f"auto-{a['id']}-{int(now)}"
        try:
            res = self.brain.chat(
                cid, f"[자동화 작업 '{a['name']}' 실행]\n{a['prompt']}", actor="automation"
            )
            summary = res["reply"][:500]
            if res["approvals"]:
                summary = "승인 대기 중: " + ", ".join(x["tool"] for x in res["approvals"])
            else:
                self.db.notify(f"자동화 완료: {a['name']}", summary)
        except Exception as e:
            summary = f"오류: {e}"
            self.db.notify(f"자동화 실패: {a['name']}", summary)
        self.db.execute("UPDATE automations SET last_result=? WHERE id=?", (summary, a["id"]))
        return summary
