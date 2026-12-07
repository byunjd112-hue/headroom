"""AURA가 사용할 수 있는 도구들.

각 도구는 위험도를 가진다:
  - "safe":    즉시 실행 (조회, 기억 저장 등)
  - "confirm": 사용자 승인 후에만 실행 (외부 전송, 장치 제어, 자동화 등록, 삭제 등)
위험도는 입력에 따라 동적으로 정해질 수도 있다 (예: 허용목록 밖 도메인 접근).
"""

from __future__ import annotations

import json
import subprocess
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Callable

import httpx2 as httpx

from . import schedule as sched
from .config import Settings
from .db import DB, new_id
from .memory import Memory
from .security import is_allowlisted, is_private_target


@dataclass
class ToolContext:
    db: DB
    memory: Memory
    settings: Settings
    http: Any = None  # 테스트에서 교체 가능


@dataclass
class Tool:
    name: str
    description: str
    schema: dict
    handler: Callable[[ToolContext, dict], str]
    risk: str | Callable[[ToolContext, dict], str] = "safe"

    def risk_for(self, ctx: ToolContext, args: dict) -> str:
        return self.risk(ctx, args) if callable(self.risk) else self.risk

    def to_api(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": self.schema,
            "strict": True,
        }


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {
        "type": "object",
        "properties": props,
        "required": required if required is not None else list(props),
        "additionalProperties": False,
    }


def _http(ctx: ToolContext):
    return ctx.http or httpx.Client(timeout=20, follow_redirects=False)


# ---------------- 기억 ----------------
def _remember(ctx: ToolContext, a: dict) -> str:
    mid = ctx.memory.add(a["content"], a["kind"], a["importance"])
    return f"저장됨 (id={mid})"


def _recall(ctx: ToolContext, a: dict) -> str:
    hits = ctx.memory.search(a["query"])
    if not hits:
        return "관련 기억 없음"
    return "\n".join(f"[{m['id']}] ({m['kind']}) {m['content']}" for m in hits)


def _forget(ctx: ToolContext, a: dict) -> str:
    return "삭제됨" if ctx.memory.delete(a["memory_id"]) else "해당 기억 없음"


# ---------------- 웹 ----------------
def _fetch_risk(ctx: ToolContext, a: dict) -> str:
    url = a.get("url", "")
    if not url.startswith("https://"):
        return "confirm"
    return "safe" if is_allowlisted(url, ctx.settings.http_allowlist) else "confirm"


def _web_fetch(ctx: ToolContext, a: dict) -> str:
    url = a["url"]
    if not url.startswith(("https://", "http://")):
        return "오류: http(s) URL만 허용됩니다"
    if is_private_target(url):
        return "차단됨: 내부망 주소에는 접근할 수 없습니다 (장치 제어는 device_command 사용)"
    r = _http(ctx).get(url, headers={"User-Agent": "AURA-personal-assistant"})
    text = r.text
    return f"HTTP {r.status_code}\n{text[:12000]}"


# ---------------- 장치 ----------------
def _list_devices(ctx: ToolContext, a: dict) -> str:
    rows = ctx.db.query("SELECT name, kind, config FROM devices ORDER BY name")
    if not rows:
        return "등록된 장치 없음. 사용자가 UI의 '장치' 탭에서 등록해야 합니다."
    out = []
    for r in rows:
        cfg = json.loads(r["config"])
        out.append(f"- {r['name']} ({r['kind']}) actions={cfg.get('actions', ['*'])}")
    return "\n".join(out)


def _device_command(ctx: ToolContext, a: dict) -> str:
    dev = ctx.db.one("SELECT * FROM devices WHERE name=?", (a["device"],))
    if not dev:
        return f"장치 '{a['device']}' 없음"
    cfg = json.loads(dev["config"])
    allowed = cfg.get("actions")
    if allowed and a["action"] not in allowed:
        return f"허용되지 않은 동작: {a['action']} (허용: {allowed})"
    payload = json.loads(a["payload_json"] or "{}")
    client = _http(ctx)
    headers = {}
    if cfg.get("token_env"):
        import os

        tok = os.environ.get(cfg["token_env"])
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
    if dev["kind"] == "home_assistant":
        # action 예: "light.turn_on"  payload 예: {"entity_id": "light.living_room"}
        domain, _, service = a["action"].partition(".")
        url = f"{cfg['base_url'].rstrip('/')}/api/services/{domain}/{service}"
        r = client.post(url, json=payload, headers=headers)
    else:  # webhook: 사용자가 만든 PC/휴대폰/IoT 엔드포인트
        r = client.post(cfg["url"], json={"action": a["action"], "payload": payload}, headers=headers)
    return f"HTTP {r.status_code}: {r.text[:2000]}"


# ---------------- 자동화 ----------------
def _schedule_automation(ctx: ToolContext, a: dict) -> str:
    try:
        nxt = sched.next_run(a["schedule"])
    except sched.ScheduleError as e:
        return f"오류: {e}"
    aid = new_id()
    ctx.db.execute(
        "INSERT INTO automations (id, name, schedule, prompt, enabled, next_run) VALUES (?,?,?,?,1,?)",
        (aid, a["name"], a["schedule"], a["prompt"], nxt.timestamp()),
    )
    return f"자동화 등록됨 (id={aid}), 다음 실행: {nxt:%Y-%m-%d %H:%M}"


def _list_automations(ctx: ToolContext, a: dict) -> str:
    rows = ctx.db.query("SELECT id, name, schedule, enabled FROM automations")
    if not rows:
        return "자동화 없음"
    return "\n".join(
        f"- [{r['id']}] {r['name']} ({r['schedule']}) {'켜짐' if r['enabled'] else '꺼짐'}"
        for r in rows
    )


# ---------------- 기타 ----------------
def _notify(ctx: ToolContext, a: dict) -> str:
    ctx.db.notify(a["title"], a["body"])
    return "알림 전송됨 (사용자 기기의 AURA 앱에 표시)"


def _now(ctx: ToolContext, a: dict) -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z (%A)")


def _propose_skill(ctx: ToolContext, a: dict) -> str:
    """자기 확장: 새 기능(HTTP API 기반 스킬)을 '제안' 상태로 저장. 사용자가 UI에서 활성화해야 사용 가능."""
    spec = {"method": a["method"].upper(), "url_template": a["url_template"]}
    if spec["method"] not in ("GET", "POST"):
        return "오류: GET/POST만 지원"
    if not spec["url_template"].startswith("https://"):
        return "오류: https URL만 허용"
    try:
        ctx.db.execute(
            "INSERT INTO skills (id, name, description, spec, status, created) VALUES (?,?,?,?,?,?)",
            (new_id(), a["name"], a["description"], json.dumps(spec), "proposed", time.time()),
        )
    except Exception:
        return "같은 이름의 스킬이 이미 있습니다"
    ctx.db.notify("새 기능 제안", f"{a['name']}: {a['description']} — '기능' 탭에서 검토 후 활성화하세요")
    return "스킬 제안이 저장되었습니다. 사용자가 검토·활성화하면 다음 대화부터 사용 가능합니다."


def _run_shell(ctx: ToolContext, a: dict) -> str:
    if not ctx.settings.enable_shell:
        return "셸 도구가 비활성화되어 있습니다 (AURA_ENABLE_SHELL=1 로 활성화)"
    p = subprocess.run(a["command"], shell=True, capture_output=True, text=True, timeout=120)
    return f"exit={p.returncode}\n{p.stdout[-6000:]}\n{p.stderr[-2000:]}"


def builtin_tools() -> list[Tool]:
    return [
        Tool(
            "remember",
            "사용자에 대해 배운 사실·선호·절차·목표를 장기 기억에 저장한다. 사용자가 알려준 개인 정보, "
            "반복되는 요청 방식, 좋아하는/싫어하는 것을 발견하면 적극적으로 저장할 것. 비밀번호·카드번호 등은 저장 금지.",
            _obj(
                {
                    "content": {"type": "string"},
                    "kind": {"type": "string", "enum": ["fact", "preference", "procedure", "goal"]},
                    "importance": {"type": "integer", "description": "1~5, 5는 항상 참고할 핵심 정보"},
                }
            ),
            _remember,
        ),
        Tool("recall", "장기 기억에서 관련 내용을 검색한다.", _obj({"query": {"type": "string"}}), _recall),
        Tool("forget", "기억 하나를 삭제한다.", _obj({"memory_id": {"type": "string"}}), _forget, "confirm"),
        Tool(
            "web_fetch",
            "웹 페이지/API를 GET으로 가져온다. 허용목록 밖 도메인은 사용자 승인이 필요하다.",
            _obj({"url": {"type": "string"}}),
            _web_fetch,
            _fetch_risk,
        ),
        Tool("list_devices", "연동된 장치 목록과 허용 동작을 본다.", _obj({}), _list_devices),
        Tool(
            "device_command",
            "연동된 장치(Home Assistant, PC/휴대폰 웹훅 등)에 명령을 보낸다. 항상 사용자 승인 필요.",
            _obj(
                {
                    "device": {"type": "string"},
                    "action": {"type": "string"},
                    "payload_json": {"type": "string", "description": "JSON 문자열, 없으면 '{}'"},
                }
            ),
            _device_command,
            "confirm",
        ),
        Tool(
            "schedule_automation",
            "반복 자동화 작업을 등록한다. schedule 형식: 'every 30m' | 'every 2h' | 'daily 08:30' | "
            "'weekly mon 09:00'. prompt는 해당 시각에 AURA가 스스로 수행할 지시문.",
            _obj(
                {
                    "name": {"type": "string"},
                    "schedule": {"type": "string"},
                    "prompt": {"type": "string"},
                }
            ),
            _schedule_automation,
            "confirm",
        ),
        Tool("list_automations", "등록된 자동화 목록.", _obj({}), _list_automations),
        Tool(
            "notify",
            "사용자의 모든 연결 기기(AURA 앱)에 알림을 보낸다.",
            _obj({"title": {"type": "string"}, "body": {"type": "string"}}),
            _notify,
        ),
        Tool("current_time", "현재 날짜와 시각.", _obj({}), _now),
        Tool(
            "propose_skill",
            "필요한 기능이 없을 때 새 HTTP API 기반 스킬을 제안한다(자기 업그레이드). 사용자가 검토 후 "
            "활성화해야 실제로 쓸 수 있다. url_template에는 {param} 자리표시자를 쓸 수 있다.",
            _obj(
                {
                    "name": {"type": "string", "description": "영문 소문자_밑줄"},
                    "description": {"type": "string"},
                    "method": {"type": "string", "enum": ["GET", "POST"]},
                    "url_template": {"type": "string"},
                }
            ),
            _propose_skill,
        ),
        Tool(
            "run_shell",
            "서버 PC에서 셸 명령을 실행한다 (기본 비활성, 항상 승인 필요).",
            _obj({"command": {"type": "string"}}),
            _run_shell,
            "confirm",
        ),
    ]


def skill_tools(ctx: ToolContext) -> list[Tool]:
    """사용자가 활성화한 스킬을 동적 도구로 변환한다."""
    out = []
    for s in ctx.db.query("SELECT * FROM skills WHERE status='active'"):
        spec = json.loads(s["spec"])

        def handler(c: ToolContext, a: dict, spec=spec) -> str:
            params = json.loads(a.get("params_json") or "{}")
            from urllib.parse import quote

            url = spec["url_template"].format(**{k: quote(str(v)) for k, v in params.items()})
            if is_private_target(url):
                return "차단됨: 내부망 주소"
            client = _http(c)
            r = client.get(url) if spec["method"] == "GET" else client.post(url, json=params)
            return f"HTTP {r.status_code}\n{r.text[:8000]}"

        def risk(c: ToolContext, a: dict, spec=spec) -> str:
            ok = spec["method"] == "GET" and is_allowlisted(spec["url_template"], c.settings.http_allowlist)
            return "safe" if ok else "confirm"

        out.append(
            Tool(
                f"skill_{s['name']}",
                f"[사용자 활성화 스킬] {s['description']} ({spec['method']} {spec['url_template']})",
                _obj({"params_json": {"type": "string", "description": "url 자리표시자 값의 JSON"}}),
                handler,
                risk,
            )
        )
    return out
