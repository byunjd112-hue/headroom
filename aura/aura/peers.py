"""다른 AI와의 협업: AURA(Claude)가 필요할 때 다른 AI에게 의견을 묻고 교차 검증한다.

OpenAI 호환 Chat Completions 형식을 쓰는 서비스면 무엇이든 연결된다.
  - OPENAI_API_KEY  (+ AURA_OPENAI_MODEL)
  - GEMINI_API_KEY  (+ AURA_GEMINI_MODEL)   — Google의 OpenAI 호환 엔드포인트
  - OLLAMA_URL      (+ AURA_OLLAMA_MODEL)   — 내 PC에서 돌리는 로컬 AI (데이터가 밖으로 안 나감)
  - AURA_PEERS      — 추가 서비스 JSON 목록:
        [{"name":"groq","base_url":"https://api.groq.com/openai/v1","key_env":"GROQ_API_KEY","model":"..."}]
클라우드 AI로 내용을 보내는 것은 외부 전송이므로 기본적으로 사용자 승인이 필요하다
(AURA_PEERS_AUTO=1 이면 승인 없이 사용). 로컬 AI는 승인 없이 사용한다.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass

import httpx2 as httpx

from .tools import Tool, ToolContext, _obj


@dataclass
class Peer:
    name: str
    base_url: str
    model: str
    key: str | None
    local: bool


def configured_peers() -> list[Peer]:
    peers = []
    if os.environ.get("OPENAI_API_KEY"):
        peers.append(Peer("openai", "https://api.openai.com/v1",
                          os.environ.get("AURA_OPENAI_MODEL", "gpt-4o"), os.environ["OPENAI_API_KEY"], False))
    if os.environ.get("GEMINI_API_KEY"):
        peers.append(Peer("gemini", "https://generativelanguage.googleapis.com/v1beta/openai",
                          os.environ.get("AURA_GEMINI_MODEL", "gemini-2.5-flash"), os.environ["GEMINI_API_KEY"], False))
    if os.environ.get("OLLAMA_URL"):
        peers.append(Peer("local", os.environ["OLLAMA_URL"].rstrip("/") + "/v1",
                          os.environ.get("AURA_OLLAMA_MODEL", "llama3.1"), None, True))
    try:
        for p in json.loads(os.environ.get("AURA_PEERS", "[]")):
            key = os.environ.get(p.get("key_env", "")) if p.get("key_env") else None
            peers.append(Peer(p["name"], p["base_url"].rstrip("/"), p["model"], key, bool(p.get("local"))))
    except (ValueError, KeyError, TypeError):
        pass
    return peers


def ask_peer(ctx: ToolContext, peer: Peer, question: str) -> str:
    headers = {"Content-Type": "application/json"}
    if peer.key:
        headers["Authorization"] = f"Bearer {peer.key}"
    client = ctx.http or httpx.Client(timeout=120)
    r = client.post(
        f"{peer.base_url}/chat/completions",
        headers=headers,
        json={"model": peer.model, "messages": [
            {"role": "system", "content": "You are a second-opinion advisor. Answer concisely and say when unsure."},
            {"role": "user", "content": question},
        ]},
    )
    if r.status_code >= 400:
        return f"{peer.name} 오류 {r.status_code}: {r.text[:300]}"
    data = r.json()
    answer = data["choices"][0]["message"]["content"]
    return f"[{peer.name} / {peer.model}의 답변 — 참고용, 그대로 믿지 말고 검증할 것]\n{answer}"


def peer_tools(ctx: ToolContext) -> list[Tool]:
    peers = {p.name: p for p in configured_peers()}
    if not peers:
        return []
    auto = os.environ.get("AURA_PEERS_AUTO", "0") == "1"

    def handler(c: ToolContext, a: dict) -> str:
        names = list(peers) if a["ai"] == "all" else [a["ai"]]
        outs = []
        for n in names:
            if n not in peers:
                outs.append(f"{n}: 설정되지 않은 AI")
                continue
            try:
                outs.append(ask_peer(c, peers[n], a["question"]))
            except Exception as e:
                outs.append(f"{n} 호출 실패: {e}")
        return "\n\n".join(outs)

    def risk(c: ToolContext, a: dict) -> str:
        targets = list(peers.values()) if a.get("ai") == "all" else [peers.get(a.get("ai"))]
        if auto or all(p is not None and p.local for p in targets):
            return "safe"
        return "confirm"

    listed = ", ".join(f"{p.name}({p.model}{', 로컬' if p.local else ''})" for p in peers.values())
    return [Tool(
        "ask_ai",
        "다른 AI에게 질문해 두 번째 의견을 받는다 (교차 검증, 다른 관점, 번역 비교 등). "
        f"사용 가능: {listed}, "
        "또는 'all'. 개인정보는 꼭 필요한 만큼만 보낼 것. 답변은 참고용이며 최종 판단은 네가 한다.",
        _obj({"ai": {"type": "string", "enum": [*peers, "all"]}, "question": {"type": "string"}}),
        handler,
        risk,
    )]
