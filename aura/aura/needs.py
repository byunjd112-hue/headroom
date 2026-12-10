"""AURA의 요청함: 스스로 업그레이드하거나 일하다가 막히면 사용자에게 필요한 것을 요청한다.

요청이 생기는 경로 3가지:
  1) 대화 중 — 작업에 필요한 키·권한·정보가 없으면 request_user_help 도구로 요청
  2) 자기 성찰 — 하루 한 번 돌아보며 "더 똑똑해지려면 필요한 것"을 요청
  3) 자동 점검 — 오래 대기 중인 승인, 검토 안 된 제안, 반복 실패, 끊긴 연동 등을 규칙으로 감지
같은 제목의 요청은 하나로 합쳐지고, 사용자가 '해결'/'무시'하면 닫힌다.
AURA는 요청을 핑계로 스스로 권한을 넓히지 않는다 — 결정은 항상 사용자가 한다.
"""

from __future__ import annotations

import json
import os
import time

from .db import DB, new_id

LOCAL_NEED = "내 PC의 무료 AI(Ollama)를 설치해 주세요"
LOCAL_HOW = ("① https://ollama.com/download 에서 Windows용 Ollama를 받아 설치하세요(무료). "
             "② 설치가 끝나면 AURA가 알아서 AI 모델을 한 번 내려받습니다(수 GB, 처음 한 번만). "
             "API 키나 요금은 필요 없고, 대화 내용이 PC 밖으로 나가지 않습니다.")

KINDS = ("credential", "permission", "setting", "information", "review", "other")

SCHEMA = """
CREATE TABLE IF NOT EXISTS needs (
    id TEXT PRIMARY KEY, title TEXT NOT NULL, detail TEXT NOT NULL, kind TEXT NOT NULL,
    source TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'open', count INTEGER NOT NULL DEFAULT 1,
    created REAL NOT NULL, updated REAL NOT NULL
);
"""


class Needs:
    def __init__(self, db: DB):
        self.db = db
        with db._lock:
            db.conn.executescript(SCHEMA)
            db.conn.commit()

    def request(self, title: str, detail: str, kind: str = "other", source: str = "aura", notify: bool = True) -> str:
        kind = kind if kind in KINDS else "other"
        title = title.strip()[:120]
        existing = self.db.one("SELECT * FROM needs WHERE title=? AND status='open'", (title,))
        if existing:
            self.db.execute("UPDATE needs SET detail=?, count=count+1, updated=? WHERE id=?",
                            (detail[:2000], time.time(), existing["id"]))
            return existing["id"]
        # 사용자가 최근(7일) 무시한 요청은 다시 귀찮게 하지 않는다
        dismissed = self.db.one("SELECT updated FROM needs WHERE title=? AND status='dismissed' ORDER BY updated DESC",
                                (title,))
        if dismissed and time.time() - dismissed["updated"] < 7 * 86400:
            return ""
        nid = new_id()
        now = time.time()
        self.db.execute(
            "INSERT INTO needs (id, title, detail, kind, source, created, updated) VALUES (?,?,?,?,?,?,?)",
            (nid, title, detail[:2000], kind, source, now, now),
        )
        self.db.audit(source, "need.opened", {"title": title, "kind": kind})
        if notify:
            self.db.notify(f"AURA 요청: {title}", detail[:200])
        return nid

    def open(self) -> list[dict]:
        return self.db.query("SELECT * FROM needs WHERE status='open' ORDER BY updated DESC")

    def resolve(self, nid: str, status: str) -> None:
        if status not in ("done", "dismissed"):
            raise ValueError("status는 done 또는 dismissed")
        self.db.execute("UPDATE needs SET status=?, updated=? WHERE id=?", (status, time.time(), nid))
        self.db.audit("user", f"need.{status}", {"id": nid})

    def auto_close(self, title: str) -> None:
        self.db.execute("UPDATE needs SET status='done', updated=? WHERE title=? AND status='open'",
                        (time.time(), title))

    # ------------------------------------------------------------------
    def run_checks(self, brain) -> list[str]:
        """규칙 기반 자동 점검. 문제가 사라지면 해당 요청을 자동으로 닫는다."""
        db, now, opened = self.db, time.time(), []

        def check(cond: bool, title: str, detail: str, kind: str):
            if cond:
                if self.request(title, detail, kind, source="auto-check", notify=False):
                    opened.append(title)
            else:
                self.auto_close(title)

        old = db.query("SELECT tool FROM approvals WHERE status='pending' AND created<?", (now - 12 * 3600,))
        check(bool(old), "오래 기다리는 승인이 있어요",
              f"{len(old)}건의 작업({', '.join(sorted({o['tool'] for o in old}))})이 12시간 넘게 승인을 기다리고 있습니다. "
              "'승인' 탭에서 처리해 주세요.", "review")

        skills = db.query("SELECT name FROM skills WHERE status='proposed' AND created<?", (now - 2 * 86400,))
        autos = db.query("SELECT name FROM automations WHERE enabled=0 AND name LIKE '[제안]%'")
        check(bool(skills or autos), "검토를 기다리는 업그레이드 제안",
              "AURA가 제안한 " + ", ".join(
                  ([f"기능 {len(skills)}개('기능' 탭)"] if skills else []) +
                  ([f"자동화 {len(autos)}개('자동화' 탭)"] if autos else [])) +
              "가 있습니다. 켜거나 거절해 주시면 그에 맞춰 학습합니다.", "review")

        loc = brain.local
        if loc:  # 무료 로컬 AI: 설치 안 됐으면 요청, 모델이 없으면 알아서 내려받기
            st = loc.status()
            check(st == "no_server", LOCAL_NEED, LOCAL_HOW, "setting")
            if st == "no_model":
                loc.pull_async(db.notify)

        errors = db.query("SELECT action, detail FROM audit WHERE ts>? AND (action='chat.error' OR detail LIKE '%\"error\"%')",
                          (now - 86400,))
        auth_err = [e for e in errors if any(k in (e["detail"] or "") for k in ("AuthenticationError", "authentication method", "api_key", "401"))]
        check(bool(auth_err), "Claude API 키를 확인해 주세요",
              "AI 호출이 인증 오류로 실패하고 있습니다. 윈도우 앱 설정(또는 ANTHROPIC_API_KEY)에서 키를 확인해 주세요.",
              "credential")
        tool_fail = {}
        for e in errors:
            if e["action"].startswith("tool."):
                tool_fail[e["action"][5:]] = tool_fail.get(e["action"][5:], 0) + 1
        repeated = {k: v for k, v in tool_fail.items() if v >= 3}
        check(bool(repeated), "반복해서 실패하는 기능이 있어요",
              "최근 하루 동안 " + ", ".join(f"{k} {v}회" for k, v in repeated.items()) +
              " 실패했습니다. 연동 설정(키·주소·권한)을 확인해 주시거나 이 기능이 필요 없으면 무시해 주세요.", "setting")

        from .integrations import google_configured, google_connected

        check(google_configured() and not google_connected(brain.ctx), "Google 연결을 마무리해 주세요",
              "Google 클라이언트는 설정됐지만 아직 연결되지 않았습니다. '보안' 탭 → Google 연결.", "permission")

        lr = json.loads(db.kv_get("last_reflect") or "{}").get("at", 0)
        reflect_on = os.environ.get("AURA_REFLECT", "1") != "0"
        check(reflect_on and lr and now - lr > 3 * 86400 and db.one(
            "SELECT COUNT(*) n FROM conversations WHERE updated>?", (lr,))["n"] > 0,
              "자기 성찰이 멈춰 있어요",
              "3일 넘게 자기 성찰(자동 업그레이드)이 성공하지 못했습니다. 서버 로그나 API 키를 확인해 주세요.", "setting")
        return opened
