"""무료 로컬 AI(Ollama) 어댑터 테스트: 가짜 Ollama 서버로 대화·도구·스트리밍·모델 다운로드를 확인한다."""

import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient

from aura.brain import Brain
from aura.config import Settings
from aura.db import DB
from aura.local_ai import OllamaClient, _ThinkFilter, to_ollama_messages
from aura.security import issue_token
from aura.server import create_app


class FakeOllama:
    def __init__(self, models=("qwen3:8b",)):
        self.models = list(models)
        self.chats: list[dict] = []
        self.replies: list[dict] = []   # 차례로 돌려줄 assistant 메시지
        owner = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj=None, lines=None):
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.end_headers()
                if lines is not None:
                    for ln in lines:
                        self.wfile.write((json.dumps(ln) + "\n").encode())
                        self.wfile.flush()
                else:
                    self.wfile.write(json.dumps(obj).encode())

            def do_GET(self):
                self._send(200, {"models": [{"name": m} for m in owner.models]})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                if self.path == "/api/pull":
                    owner.models.append(body["model"])
                    return self._send(200, lines=[{"status": "pulling", "total": 10, "completed": 5},
                                                  {"status": "success"}])
                if body["model"] not in owner.models:
                    return self._send(404, {"error": f'model "{body["model"]}" not found, try pulling it first'})
                owner.chats.append(body)
                msg = owner.replies.pop(0)
                if not body["stream"]:
                    return self._send(200, {"message": msg, "done": True})
                text = msg.get("content", "")
                lines = [{"message": {"role": "assistant", "content": text[i:i + 4]}, "done": False}
                         for i in range(0, len(text), 4)]
                if msg.get("tool_calls"):
                    lines.append({"message": {"role": "assistant", "content": "", "tool_calls": msg["tool_calls"]}, "done": False})
                lines.append({"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop"})
                self._send(200, lines=lines)

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.srv.server_address[1]}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()


@pytest.fixture
def env(tmp_path):
    settings = Settings(data_dir=tmp_path)
    settings.ensure_dirs()
    return settings, DB(settings.db_path)


def test_think_filter_hides_reasoning_across_chunks():
    f = _ThinkFilter()
    out = "".join(f.feed(c) for c in ["<thi", "nk>속으로 생각", "중</thi", "nk>\n안녕", "하세요"])
    assert out == "안녕하세요"


def test_message_conversion_keeps_tool_flow():
    msgs = [
        {"role": "user", "content": "몇 시야?"},
        {"role": "assistant", "content": [{"type": "tool_use", "id": "t1", "name": "current_time", "input": {}}]},
        {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t1", "content": "10시"}]},
    ]
    out = to_ollama_messages([{"type": "text", "text": "규칙"}], msgs)
    assert out[0] == {"role": "system", "content": "규칙"}
    assert out[2]["tool_calls"][0]["function"]["name"] == "current_time"
    assert out[3] == {"role": "tool", "content": "10시", "tool_name": "current_time"}


def test_local_brain_chats_with_tools_and_streams(env):
    settings, db = env
    fake = FakeOllama()
    fake.replies = [
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "current_time", "arguments": {}}}]},
        {"role": "assistant", "content": "<think>시간 확인함</think>지금 시각을 알려드릴게요."},
        {"role": "assistant", "content": "스트리밍도 무료로 됩니다"},
    ]
    brain = Brain(db, settings, client=OllamaClient(url=fake.url, model="qwen3:8b"))
    res = brain.chat(None, "지금 몇 시야?")
    assert res["reply"] == "지금 시각을 알려드릴게요."
    assert fake.chats[0]["tools"] and fake.chats[1]["messages"][-1]["role"] == "tool"
    assert fake.chats[0]["options"]["num_ctx"] >= 8192
    assert "무료" in brain.model_label()

    c = TestClient(create_app(settings, brain=brain, start_scheduler=False))
    h = {"Authorization": f"Bearer {issue_token(db, 't')}"}
    lines = [json.loads(x) for x in c.post("/api/chat/stream", json={"message": "hi"}, headers=h).text.splitlines()]
    assert "".join(e["text"] for e in lines if e["type"] == "text") == "스트리밍도 무료로 됩니다"
    assert lines[-1]["type"] == "done"
    assert "무료" in c.get("/api/status", headers=h).json()["model"]


def test_local_ai_missing_server_asks_user(env):
    settings, db = env
    brain = Brain(db, settings, client=OllamaClient(url="http://127.0.0.1:9", model="qwen3:8b"))
    c = TestClient(create_app(settings, brain=brain, start_scheduler=False))
    h = {"Authorization": f"Bearer {issue_token(db, 't')}"}
    last = json.loads(c.post("/api/chat/stream", json={"message": "hi"}, headers=h).text.splitlines()[-1])
    assert last["code"] == "local_ai" and "ollama.com" in last["error"]
    assert [n["title"] for n in brain.needs.open()] == ["내 PC의 무료 AI(Ollama)를 설치해 주세요"]


def test_local_ai_downloads_missing_model_then_works(env):
    settings, db = env
    fake = FakeOllama(models=[])
    fake.replies = [{"role": "assistant", "content": "준비됐어요"}]
    brain = Brain(db, settings, client=OllamaClient(url=fake.url, model="qwen3:8b"))
    titles = []
    db.listeners.append(lambda t, b: titles.append(t))
    brain.needs.run_checks(brain)          # 자동 점검이 모델 없음을 발견 → 알아서 내려받기
    for _ in range(50):
        if "AI 준비 완료" in titles:
            break
        time.sleep(0.05)
    assert titles[:2] == ["AI 모델 다운로드 시작", "AI 준비 완료"]
    assert brain.local.status() == "ok"
    assert brain.chat(None, "안녕")["reply"] == "준비됐어요"


def test_brain_mode_auto(monkeypatch):
    from aura.local_ai import brain_mode
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.delenv("ANTHROPIC_AUTH_TOKEN", raising=False)
    monkeypatch.delenv("AURA_BRAIN", raising=False)
    assert brain_mode() == "local"                      # 키가 없으면 무료 로컬 AI
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-x")
    assert brain_mode() == "claude"
    monkeypatch.setenv("AURA_BRAIN", "local")
    assert brain_mode() == "local"                      # 사용자가 고르면 그대로
