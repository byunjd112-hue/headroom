"""내 PC에서 돌리는 무료 AI(Ollama)를 AURA의 두뇌로 쓰기 위한 어댑터.

API 키·요금이 없고, 대화 내용이 PC 밖으로 나가지 않는다.
Brain이 쓰는 Claude SDK 호출 모양(client.beta.messages.create / .stream)을 그대로 흉내 내므로
대화·도구 사용·승인 흐름·자기 성찰이 Claude일 때와 똑같이 동작한다.

필요한 것: https://ollama.com/download 에서 Ollama 설치. 모델은 AURA가 처음 한 번 자동으로 내려받는다.
"""

from __future__ import annotations

import json
import os
import re
import threading
import urllib.error
import urllib.request
from contextlib import contextmanager
from typing import Any, Callable, Iterator

DEFAULT_URL = "http://127.0.0.1:11434"
DEFAULT_MODEL = "qwen3:8b"   # 도구 사용·한국어가 되는 가벼운 모델 (메모리 약 6GB)

# 로컬 주소는 회사·시스템 프록시를 거치지 않게 한다
_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class LocalAIError(RuntimeError):
    """로컬 AI 관련 오류. code: no_server | no_model | error"""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class _Msg:
    def __init__(self, content: list[dict], stop_reason: str):
        self.content = content
        self.stop_reason = stop_reason


_THINK_RE = re.compile(r"<think>.*?(</think>|$)", re.S)


def _strip_think(text: str) -> str:
    return _THINK_RE.sub("", text).lstrip("\n") if "<think>" in text else text


class _ThinkFilter:
    """스트리밍 중에 <think>…</think> 부분은 화면에 내보내지 않는다."""

    def __init__(self):
        self.buf, self.inside = "", False

    def feed(self, chunk: str) -> str:
        self.buf += chunk
        out = ""
        while self.buf:
            if self.inside:
                end = self.buf.find("</think>")
                if end < 0:
                    self.buf = self.buf[-8:]
                    return out
                self.buf, self.inside = self.buf[end + 8:].lstrip("\n"), False
            else:
                start = self.buf.find("<think>")
                if start < 0:
                    keep = next((i for i in range(1, 7) if "<think>".startswith(self.buf[-i:])), 0)
                    out += self.buf[: len(self.buf) - keep] if keep else self.buf
                    self.buf = self.buf[len(self.buf) - keep:] if keep else ""
                    return out
                out += self.buf[:start]
                self.buf, self.inside = self.buf[start + 7:], True
        return out


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    parts = []
    for b in content or []:
        if isinstance(b, dict) and b.get("type") == "text":
            parts.append(b.get("text", ""))
        elif isinstance(b, str):
            parts.append(b)
    return "\n".join(p for p in parts if p)


def to_ollama_messages(system: Any, messages: list[dict]) -> list[dict]:
    """Claude 형식 대화 → Ollama 형식."""
    out: list[dict] = []
    sys_text = _text_of(system) if system else ""
    if sys_text:
        out.append({"role": "system", "content": sys_text})
    names: dict[str, str] = {}
    for m in messages:
        role, content = m["role"], m["content"]
        if isinstance(content, str):
            out.append({"role": role, "content": content})
            continue
        if role == "assistant":
            calls = []
            for b in content:
                if b.get("type") == "tool_use":
                    names[b["id"]] = b["name"]
                    calls.append({"function": {"name": b["name"], "arguments": b.get("input") or {}}})
            msg: dict = {"role": "assistant", "content": _text_of(content)}
            if calls:
                msg["tool_calls"] = calls
            out.append(msg)
            continue
        # user: 도구 결과는 tool 메시지로, 나머지 글은 user 메시지로
        for b in content:
            if b.get("type") == "tool_result":
                res = b.get("content")
                text = res if isinstance(res, str) else _text_of(res)
                if b.get("is_error"):
                    text = "오류: " + text
                out.append({"role": "tool", "content": text, "tool_name": names.get(b.get("tool_use_id"), "")})
        text = _text_of(content)
        if text:
            out.append({"role": "user", "content": text})
    return out


def to_ollama_tools(tools: list[dict] | None) -> list[dict]:
    return [{"type": "function", "function": {"name": t["name"], "description": t.get("description", ""),
                                              "parameters": t.get("input_schema") or {"type": "object"}}}
            for t in tools or [] if "name" in t]


class _Messages:
    def __init__(self, client: "OllamaClient"):
        self.c = client

    def _body(self, kw: dict, stream: bool) -> dict:
        body: dict[str, Any] = {
            "model": self.c.model,
            "messages": to_ollama_messages(kw.get("system"), kw.get("messages", [])),
            "stream": stream,
            "options": {"num_ctx": self.c.num_ctx},
            "keep_alive": "30m",
        }
        tools = to_ollama_tools(kw.get("tools"))
        if tools:
            body["tools"] = tools
        fmt = (kw.get("output_config") or {}).get("format")
        if fmt and fmt.get("type") == "json_schema":
            body["format"] = fmt["schema"]
        return body

    def _blocks(self, text: str, calls: list[dict]) -> _Msg:
        content: list[dict] = []
        text = _strip_think(text).strip()
        if text:
            content.append({"type": "text", "text": text})
        for c in calls:
            fn = c.get("function", {})
            args = fn.get("arguments") or {}
            if isinstance(args, str):
                try:
                    args = json.loads(args)
                except ValueError:
                    args = {}
            self.c._n += 1
            content.append({"type": "tool_use", "id": f"local_{self.c._n}", "name": fn.get("name", ""), "input": args})
        return _Msg(content, "tool_use" if calls else "end_turn")

    def create(self, **kw) -> _Msg:
        with self.c._post("/api/chat", self._body(kw, False)) as r:
            msg = json.loads(r.read()).get("message", {})
        return self._blocks(msg.get("content", ""), msg.get("tool_calls") or [])

    @contextmanager
    def stream(self, **kw):
        with self.c._post("/api/chat", self._body(kw, True)) as r:
            yield _Stream(self, r)


class _Stream:
    def __init__(self, messages: _Messages, resp):
        self.m, self.r = messages, resp
        self.text, self.calls, self.done = "", [], False

    @property
    def text_stream(self) -> Iterator[str]:
        f = _ThinkFilter()
        for line in self.r:
            if not line.strip():
                continue
            ev = json.loads(line)
            if ev.get("error"):
                raise LocalAIError("error", ev["error"])
            msg = ev.get("message") or {}
            self.calls.extend(msg.get("tool_calls") or [])
            chunk = msg.get("content") or ""
            if chunk:
                self.text += chunk
                shown = f.feed(chunk)
                if shown:
                    yield shown
            if ev.get("done"):
                self.done = True
                break

    def get_final_message(self) -> _Msg:
        if not self.done:
            for _ in self.text_stream:
                pass
        return self.m._blocks(self.text, self.calls)


class OllamaClient:
    """Claude SDK 클라이언트와 같은 모양으로 쓰는 로컬 AI 클라이언트."""

    def __init__(self, url: str | None = None, model: str | None = None, num_ctx: int | None = None):
        self.url = (url or os.environ.get("OLLAMA_URL") or DEFAULT_URL).rstrip("/")
        self.model = model or os.environ.get("AURA_LOCAL_MODEL") or DEFAULT_MODEL
        self.num_ctx = num_ctx or int(os.environ.get("AURA_LOCAL_CTX", "16384"))
        self.beta = type("Beta", (), {})()
        self.beta.messages = _Messages(self)
        self.messages = self.beta.messages
        self._n = 0
        self.pulling: dict | None = None   # 모델 다운로드 진행 상황
        self._pull_lock = threading.Lock()

    # ---------------- HTTP ----------------
    def _post(self, path: str, body: dict, timeout: float = 600):
        req = urllib.request.Request(self.url + path, data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            return _opener.open(req, timeout=timeout)
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", "replace")
            try:
                detail = json.loads(detail).get("error", detail)
            except ValueError:
                pass
            if e.code == 404 and "not found" in detail:
                raise LocalAIError("no_model", f"AI 모델 '{self.model}'이(가) 아직 내려받아지지 않았어요.") from None
            raise LocalAIError("error", f"로컬 AI 오류 ({e.code}): {detail}") from None
        except (urllib.error.URLError, ConnectionError, TimeoutError, OSError) as e:
            raise LocalAIError("no_server", f"내 PC의 AI(Ollama)에 연결할 수 없어요: {e}") from None

    # ---------------- 상태·모델 준비 ----------------
    def status(self) -> str:
        """ok | no_server | no_model | pulling"""
        if self.pulling and not self.pulling.get("done"):
            return "pulling"
        try:
            with _opener.open(self.url + "/api/tags", timeout=3) as r:
                names = {m.get("name") for m in json.loads(r.read()).get("models", [])}
        except Exception:
            return "no_server"
        want = self.model if ":" in self.model else self.model + ":latest"
        return "ok" if want in names or self.model in names else "no_model"

    def pull_async(self, on_event: Callable[[str, str], None] | None = None) -> bool:
        """모델을 백그라운드로 내려받는다. 이미 받는 중이면 False."""
        with self._pull_lock:
            if self.pulling and not self.pulling.get("done"):
                return False
            self.pulling = {"model": self.model, "percent": 0, "done": False, "error": None}

        def run():
            note = on_event or (lambda t, b: None)
            note("AI 모델 다운로드 시작", f"{self.model} (처음 한 번만, 수 GB) — 끝나면 알려드릴게요.")
            try:
                with self._post("/api/pull", {"model": self.model, "stream": True}, timeout=3600) as r:
                    for line in r:
                        if not line.strip():
                            continue
                        ev = json.loads(line)
                        if ev.get("error"):
                            raise LocalAIError("error", ev["error"])
                        if ev.get("total"):
                            self.pulling["percent"] = int(ev.get("completed", 0) * 100 / ev["total"])
                self.pulling.update(done=True, percent=100)
                note("AI 준비 완료", f"{self.model} 모델을 내려받았어요. 이제 무료로 대화할 수 있습니다.")
            except Exception as e:  # noqa: BLE001
                self.pulling.update(done=True, error=str(e))
                note("AI 모델 다운로드 실패", str(e)[:200])

        threading.Thread(target=run, name="aura-model-pull", daemon=True).start()
        return True


def brain_mode() -> str:
    """claude | local. AURA_BRAIN=auto(기본)이면 Claude 키가 있을 때만 Claude, 없으면 무료 로컬 AI."""
    mode = os.environ.get("AURA_BRAIN", "auto").lower()
    if mode in ("claude", "local"):
        return mode
    return "claude" if (os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")) else "local"
