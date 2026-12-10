"""AURA 테스트: 실제 API 호출 없이 가짜 Claude 클라이언트로 전체 흐름을 검증한다."""

from __future__ import annotations

import copy
import json
from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from aura import schedule as sched
from aura.automation import Scheduler
from aura.brain import APPROVAL_DENIED, Brain
from aura.config import Settings
from aura.db import DB
from aura.security import create_pairing_code, is_allowlisted, issue_token, verify_token
from aura.server import create_app


class FakeClient:
    """미리 정한 응답을 순서대로 돌려주는 가짜 Claude."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create, stream=self._stream))

    def _stream(self, **kw):
        resp = self._create(**kw)
        texts = [b["text"] for b in resp.content if b.get("type") == "text"]

        class _S:
            text_stream = iter(texts)

            def get_final_message(self):
                return resp

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return _S()

    def _create(self, **kw):
        self.calls.append(copy.deepcopy(kw))
        content, stop = self.responses.pop(0)
        return SimpleNamespace(content=content, stop_reason=stop)


def text(t):
    return {"type": "text", "text": t}


def tool_use(i, name, inp):
    return {"type": "tool_use", "id": i, "name": name, "input": inp}


@pytest.fixture
def env(tmp_path):
    settings = Settings(data_dir=tmp_path)
    settings.ensure_dirs()
    db = DB(settings.db_path)
    return settings, db


def test_safe_tool_runs_and_learns(env):
    settings, db = env
    fake = FakeClient([
        ([text("기억할게요."), tool_use("t1", "remember", {"content": "사용자는 커피를 싫어한다", "kind": "preference", "importance": 4})], "tool_use"),
        ([text("저장했어요!")], "end_turn"),
    ])
    brain = Brain(db, settings, client=fake)
    r = brain.chat(None, "난 커피 싫어해")
    assert r["approvals"] == []
    assert "저장했어요" in r["reply"]
    assert any("커피" in m["content"] for m in brain.memory.all())
    # 두 번째 호출 시 기억이 시스템 프롬프트에 들어가는지 (학습 반영)
    fake.responses.append(([text("네")], "end_turn"))
    brain.chat(r["conversation_id"], "음료 추천해줘")
    assert "커피" in fake.calls[-1]["system"][1]["text"]
    # 안전 거절 시 자동 대체 모델 옵션
    assert fake.calls[0]["fallbacks"] == "default"


def test_risky_tool_requires_approval_then_resumes(env):
    settings, db = env
    fake = FakeClient([
        ([tool_use("t1", "schedule_automation", {"name": "브리핑", "schedule": "daily 08:00", "prompt": "날씨 요약"})], "tool_use"),
        ([text("등록 완료")], "end_turn"),
    ])
    brain = Brain(db, settings, client=fake)
    r = brain.chat(None, "매일 아침 브리핑해줘")
    assert len(r["approvals"]) == 1
    assert db.query("SELECT * FROM automations") == []  # 승인 전엔 실행 안 됨

    # 승인 대기 중 새 메시지는 막힌다
    blocked = brain.chat(r["conversation_id"], "다른 질문")
    assert "승인" in blocked["reply"]

    r2 = brain.resolve(r["approvals"][0]["id"], approve=True)
    assert "등록 완료" in r2["reply"]
    assert len(db.query("SELECT * FROM automations")) == 1
    last_user = fake.calls[-1]["messages"][-1]
    assert last_user["content"][0]["tool_use_id"] == "t1"


def test_denied_tool_never_executes(env):
    settings, db = env
    db.execute(
        "INSERT INTO devices (id, name, kind, config, created) VALUES ('d','light','webhook','{\"url\":\"https://x\"}',0)"
    )
    fake = FakeClient([
        ([tool_use("t1", "device_command", {"device": "light", "action": "on", "payload_json": "{}"})], "tool_use"),
        ([text("알겠어요, 취소했습니다")], "end_turn"),
    ])
    brain = Brain(db, settings, client=fake)
    called = []
    brain.ctx.http = SimpleNamespace(post=lambda *a, **k: called.append(a))
    r = brain.chat(None, "불 켜")
    brain.resolve(r["approvals"][0]["id"], approve=False)
    assert called == []
    result = fake.calls[-1]["messages"][-1]["content"][0]
    assert result["is_error"] and result["content"] == APPROVAL_DENIED


def test_fetch_risk_depends_on_allowlist(env):
    settings, db = env
    brain = Brain(db, settings, client=FakeClient([]))
    t = brain.tools()["web_fetch"]
    assert t.risk_for(brain.ctx, {"url": "https://ko.wikipedia.org/wiki/AI"}) == "safe"
    assert t.risk_for(brain.ctx, {"url": "https://evil.example.com"}) == "confirm"
    assert is_allowlisted("https://api.open-meteo.com/v1", settings.http_allowlist)
    assert "run_shell" not in brain.tools()  # 셸은 기본 비활성


def test_schedule_parsing():
    base = datetime(2026, 12, 7, 10, 0)  # 월요일
    assert sched.next_run("daily 08:30", base) == datetime(2026, 12, 8, 8, 30)
    assert sched.next_run("every 2h", base) == datetime(2026, 12, 7, 12, 0)
    assert sched.next_run("weekly wed 09:00", base) == datetime(2026, 12, 9, 9, 0)
    with pytest.raises(sched.ScheduleError):
        sched.next_run("every 1m")
    with pytest.raises(sched.ScheduleError):
        sched.next_run("sometimes")


def test_scheduler_runs_due_automation(env):
    settings, db = env
    fake = FakeClient([([text("오늘은 맑음")], "end_turn")])
    brain = Brain(db, settings, client=fake)
    db.execute(
        "INSERT INTO automations (id, name, schedule, prompt, enabled, next_run) VALUES ('a','날씨','every 1h','날씨',1,0)"
    )
    ran = Scheduler(brain).tick()
    assert ran == ["a"]
    a = db.one("SELECT * FROM automations")
    assert a["last_result"] == "오늘은 맑음" and a["next_run"] > 0
    assert db.query("SELECT * FROM notifications")


def test_tokens_and_pairing(env):
    settings, db = env
    tok = issue_token(db, "pc")
    assert verify_token(db, tok)["name"] == "pc"
    assert verify_token(db, "aura_wrong") is None
    assert "aura_" not in str(db.query("SELECT * FROM tokens"))  # 평문 저장 안 함


def test_api_auth_and_flow(env):
    settings, db = env
    fake = FakeClient([([text("안녕하세요")], "end_turn")])
    brain = Brain(db, settings, client=fake)
    app = create_app(settings, brain=brain, start_scheduler=False)
    c = TestClient(app)
    assert c.get("/api/status").status_code == 401
    assert c.get("/").status_code == 200
    assert "frame-ancestors 'none'" in c.get("/").headers["content-security-policy"]

    code = create_pairing_code(db)
    assert c.post("/api/pair", json={"code": "000000" if code != "000000" else "111111", "device_name": "x"}).status_code == 403
    tok = c.post("/api/pair", json={"code": code, "device_name": "phone"}).json()["token"]
    assert c.post("/api/pair", json={"code": code, "device_name": "phone2"}).status_code == 403  # 1회용

    h = {"Authorization": f"Bearer {tok}"}
    r = c.post("/api/chat", json={"message": "hi"}, headers=h).json()
    assert r["reply"] == "안녕하세요"
    conv = c.get(f"/api/conversations/{r['conversation_id']}", headers=h).json()
    assert [m["role"] for m in conv["messages"]] == ["user", "assistant"]
    assert c.post("/api/automations", json={"name": "x", "schedule": "bad", "prompt": "p"}, headers=h).status_code == 400
    assert c.post("/api/memories", json={"content": "생일은 3월 1일", "kind": "fact"}, headers=h).status_code == 200
    assert c.get("/api/status", headers=h).json()["memories"] == 1


def test_mobile_app_cors_and_health(env):
    settings, db = env
    app = create_app(settings, brain=Brain(db, settings, client=FakeClient([])), start_scheduler=False)
    c = TestClient(app)
    assert c.get("/api/health").json()["ok"]
    pre = {"Origin": "http://localhost", "Access-Control-Request-Method": "POST",
           "Access-Control-Request-Headers": "authorization,content-type"}
    r = c.options("/api/chat", headers=pre)
    assert r.headers.get("access-control-allow-origin") == "http://localhost"
    evil = c.options("/api/chat", headers={**pre, "Origin": "https://evil.example"})
    assert "access-control-allow-origin" not in evil.headers


def test_streaming_emits_events(env):
    settings, db = env
    fake = FakeClient([
        ([text("확인해볼게요"), tool_use("t1", "current_time", {})], "tool_use"),
        ([text("지금은 오후입니다")], "end_turn"),
    ])
    brain = Brain(db, settings, client=fake)
    events = []
    r = brain.chat(None, "몇 시야?", emit=events.append)
    kinds = [e["type"] for e in events]
    assert kinds == ["text", "tool", "round", "text"]
    assert r["reply"].endswith("지금은 오후입니다")

    app = create_app(settings, brain=Brain(db, settings, client=FakeClient([([text("안녕")], "end_turn")])),
                     start_scheduler=False)
    c = TestClient(app)
    h = {"Authorization": f"Bearer {issue_token(db, 't')}"}
    lines = [json.loads(x) for x in c.post("/api/chat/stream", json={"message": "hi"}, headers=h).text.splitlines()]
    assert lines[0] == {"type": "text", "text": "안녕"} and lines[-1]["type"] == "done"


def test_integration_tools_only_when_configured(env, monkeypatch):
    settings, db = env
    brain = Brain(db, settings, client=FakeClient([]))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    assert "github_activity" not in brain.tools() and "gmail_search" not in brain.tools()
    monkeypatch.setenv("GITHUB_TOKEN", "x")
    t = brain.tools()
    assert t["github_activity"].risk_for(brain.ctx, {}) == "safe"
    assert t["github_create_issue"].risk_for(brain.ctx, {}) == "confirm"


def test_google_oauth_flow_and_gmail(env, monkeypatch):
    from aura import integrations as integ

    settings, db = env
    monkeypatch.setenv("GOOGLE_CLIENT_ID", "cid")
    monkeypatch.setenv("GOOGLE_CLIENT_SECRET", "sec")
    brain = Brain(db, settings, client=FakeClient([]))
    url = integ.google_auth_url(brain.ctx, "http://127.0.0.1:8787/api/google/callback")
    assert "code_challenge_method=S256" in url
    state = url.split("state=")[1].split("&")[0]

    posted = []

    class FakeHttp:
        def post(self, url, data=None, json=None, headers=None):
            posted.append((url, data, json))
            if "oauth2" in url:
                return SimpleNamespace(status_code=200, json=lambda: {"access_token": "A", "refresh_token": "R", "expires_in": 3600})
            return SimpleNamespace(status_code=200, json=lambda: {"id": "sent1"})

        def get(self, url, params=None, headers=None):
            assert headers["Authorization"] == "Bearer A"
            if url.endswith("/messages"):
                return SimpleNamespace(status_code=200, json=lambda: {"messages": [{"id": "m1"}]})
            return SimpleNamespace(status_code=200, json=lambda: {
                "snippet": "회의 안내", "payload": {"headers": [{"name": "Subject", "value": "회의"}]}})

    brain.ctx.http = FakeHttp()
    with pytest.raises(ValueError):
        integ.google_finish(brain.ctx, "forged-state", "code")
    integ.google_finish(brain.ctx, state, "code")
    assert posted[0][1]["code_verifier"]  # PKCE
    tools = brain.tools()
    assert tools["gmail_send"].risk_for(brain.ctx, {}) == "confirm"
    out = tools["gmail_search"].handler(brain.ctx, {"query": "회의", "max_results": 5})
    assert "회의" in out and out.startswith("[외부 데이터")
    with pytest.raises(ValueError):  # state는 1회용
        integ.google_finish(brain.ctx, state, "code")


def test_notify_triggers_push_listeners(env):
    settings, db = env
    got = []
    db.listeners.append(lambda t, b: got.append(t))
    db.notify("승인 필요", "x")
    assert got == ["승인 필요"]


def test_pc_index_search_and_safety(env, tmp_path):
    import zipfile

    from aura.files import FileIndex

    settings, db = env
    docs = tmp_path / "docs"
    (docs / "sub").mkdir(parents=True)
    (docs / "회의록.txt").write_text("2027 예산 계획: 마케팅 비용 증액", encoding="utf-8")
    (docs / "sub" / "notes.md").write_text("project roadmap for AURA", encoding="utf-8")
    (docs / ".env").write_text("API_KEY=secret")
    (docs / "passwords.txt").write_text("my password 1234")
    with zipfile.ZipFile(docs / "보고서.docx", "w") as z:
        z.writestr("word/document.xml", "<w:document><w:t>분기 매출 보고서</w:t></w:document>")
    fi = FileIndex(db)
    with pytest.raises(ValueError):
        fi.add_root(str(tmp_path / "nope"))
    fi.add_root(str(docs))
    fi.scan()
    assert [h["name"] for h in fi.search("예산")] == ["회의록.txt"]           # 2글자 한국어
    assert [h["name"] for h in fi.search("roadmap")] == ["notes.md"]          # 3글자 이상 FTS
    assert [h["name"] for h in fi.search("매출 보고서")] == ["보고서.docx"]   # docx
    assert fi.search("secret") == [] and fi.search("1234") == []              # 비밀 파일 제외
    assert fi.is_allowed(str(docs / "sub" / "notes.md"))
    assert fi.is_allowed(str(docs / ".." / ".." / "etc" / "passwd")) is None  # 경로 우회 차단
    assert fi.is_allowed(str(docs / "passwords.txt")) is None
    (docs / "회의록.txt").unlink()
    fi.scan()
    assert fi.search("예산") == []                                            # 삭제 반영

    brain = Brain(db, settings, client=FakeClient([]))
    tools = brain.tools()
    assert "pc_search" in tools and tools["pc_read_file"].risk_for(brain.ctx, {}) == "safe"
    assert "읽을 수 없는" in tools["pc_read_file"].handler(brain.ctx, {"path": "/etc/passwd"})


def test_other_ai_peers(env, monkeypatch):
    settings, db = env
    monkeypatch.setenv("OPENAI_API_KEY", "k")
    monkeypatch.setenv("OLLAMA_URL", "http://localhost:11434")
    brain = Brain(db, settings, client=FakeClient([]))
    t = brain.tools()["ask_ai"]
    assert t.risk_for(brain.ctx, {"ai": "local", "question": "q"}) == "safe"     # 로컬 AI는 바로
    assert t.risk_for(brain.ctx, {"ai": "openai", "question": "q"}) == "confirm"  # 클라우드는 승인
    assert t.risk_for(brain.ctx, {"ai": "all", "question": "q"}) == "confirm"
    sent = []
    brain.ctx.http = SimpleNamespace(post=lambda url, headers, json: (sent.append(url), SimpleNamespace(
        status_code=200, json=lambda: {"choices": [{"message": {"content": "42"}}]}))[1])
    out = t.handler(brain.ctx, {"ai": "all", "question": "q"})
    assert out.count("42") == 2 and sent[1] == "http://localhost:11434/v1/chat/completions"


def test_reflection_learns_and_proposes(env):
    from aura.brain import reflect

    settings, db = env
    plan = {
        "summary": "매일 아침 날씨를 물어보셔서 자동화를 제안합니다.",
        "memories": [{"content": "사용자는 서울에 산다", "kind": "fact", "importance": 4}],
        "automations": [{"name": "아침 날씨", "schedule": "daily 07:00", "prompt": "날씨 알려줘", "reason": "매일 질문"}],
        "skills": [{"name": "bad", "description": "x", "method": "GET", "url_template": "http://insecure", "reason": "r"}],
        "requests": [{"title": "날씨 API 키가 필요해요", "detail": "설정에 키를 넣어주세요", "kind": "credential"}],
    }
    fake = FakeClient([([text(json.dumps(plan, ensure_ascii=False))], "end_turn")])
    brain = Brain(db, settings, client=fake)
    db.save_conversation("c1", [{"role": "user", "content": "서울 날씨 어때?"}], title="날씨")
    res = reflect(brain)
    assert res["applied"] == {"memories": 1, "automations": 1, "skills": 0, "requests": 1}  # http 스킬은 거부
    assert brain.needs.open()[0]["title"] == "날씨 API 키가 필요해요"
    auto = db.one("SELECT * FROM automations")
    assert auto["enabled"] == 0 and auto["name"].startswith("[제안]")     # 사용자가 켜야 동작
    assert fake.calls[0]["output_config"]["format"]["type"] == "json_schema"


def test_needs_realtime_requests(env):
    settings, db = env
    fake = FakeClient([
        ([tool_use("t1", "request_user_help", {"title": "Gmail 연결이 필요해요", "detail": "보안 탭에서 연결", "kind": "permission"})], "tool_use"),
        ([text("연결되면 이어서 할게요")], "end_turn"),
    ])
    brain = Brain(db, settings, client=fake)
    pushed = []
    db.listeners.append(lambda t, b: pushed.append(t))
    brain.chat(None, "메일 정리해줘")
    assert pushed == ["AURA 요청: Gmail 연결이 필요해요"]                 # 즉시 알림
    assert brain.needs.request("Gmail 연결이 필요해요", "다시", "permission") # 중복은 합쳐짐
    [n] = brain.needs.open()
    assert n["count"] == 2
    brain.needs.resolve(n["id"], "dismissed")
    assert brain.needs.request("Gmail 연결이 필요해요", "또", "permission") == ""  # 무시한 건 7일간 재요청 안 함

    # 자동 점검: 오래된 승인 → 요청 열림, 처리되면 자동으로 닫힘
    db.execute("INSERT INTO approvals (id, conversation_id, tool_use_id, tool, input, status, created) "
               "VALUES ('a1','c','t','gmail_send','{}','pending',0)")
    assert "오래 기다리는 승인이 있어요" in brain.needs.run_checks(brain)
    db.execute("UPDATE approvals SET status='approved'")
    brain.needs.run_checks(brain)
    assert all(n["title"] != "오래 기다리는 승인이 있어요" for n in brain.needs.open())


def test_missing_api_key_is_explained_and_requested(env):
    """키가 없으면 영어 예외 대신 한국어 안내 + 실시간 요청, 성공하면 요청이 자동으로 닫힌다."""
    settings, db = env

    class NoKey:
        class beta:
            class messages:
                @staticmethod
                def stream(**kw):
                    raise TypeError('"Could not resolve authentication method. Expected one of api_key, '
                                    'auth_token, or credentials to be set."')
                create = stream

    brain = Brain(db, settings, client=NoKey())
    app = create_app(settings, brain=brain, start_scheduler=False)
    c = TestClient(app)
    h = {"Authorization": f"Bearer {issue_token(db, 't')}"}
    last = json.loads(c.post("/api/chat/stream", json={"message": "오늘 일정은?"}, headers=h).text.splitlines()[-1])
    assert last["type"] == "error" and last["code"] == "api_key"
    assert "API 키가 아직 설정되지 않았어요" in last["error"] and "설정" in last["error"]
    assert [n["title"] for n in brain.needs.open()] == ["Claude API 키를 확인해 주세요"]

    brain._client = FakeClient([([text("좋아요")], "end_turn")])
    assert c.post("/api/chat/stream", json={"message": "다시"}, headers=h).text.splitlines()[-1].find('"done"') > 0
    assert brain.needs.open() == []


def test_events_stream_delivers_notifications(tmp_path):
    """실제 서버 프로세스를 띄워 실시간 이벤트가 즉시 도착하는지 확인한다."""
    import os
    import socket
    import subprocess
    import sys
    import time as _t

    import httpx2

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "AURA_DATA_DIR": str(tmp_path), "AURA_PORT": str(port), "AURA_LOG": "warning"}
    token = json.loads(subprocess.check_output([sys.executable, "-m", "aura", "init", "--json"], env=env))["token"]
    proc = subprocess.Popen([sys.executable, "-m", "aura", "serve"], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        base, h = f"http://127.0.0.1:{port}", {"Authorization": f"Bearer {token}"}
        for _ in range(50):
            try:
                httpx2.get(base + "/api/health")
                break
            except httpx2.HTTPError:
                _t.sleep(0.2)
        with httpx2.stream("GET", base + "/api/events", headers=h, timeout=10) as r:
            lines = r.iter_lines()
            assert json.loads(next(lines))["type"] == "hello"
            start = _t.time()
            httpx2.post(base + "/api/push/test", headers=h)
            ev = json.loads(next(lines))
            assert ev["type"] == "notify" and ev["title"] == "테스트 알림"
            assert _t.time() - start < 2  # 실시간 (폴링 아님)
    finally:
        proc.terminate()
        proc.wait(10)
