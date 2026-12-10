"""AURA 서버: PC에서 실행하고, 휴대폰·태블릿·다른 PC는 브라우저(PWA)로 접속한다."""

from __future__ import annotations

import json
import os
import queue
import threading
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import schedule as sched
from .automation import Scheduler
from .brain import Brain
from .config import Settings
from .db import DB, new_id
from . import integrations as integ
from .peers import configured_peers
from .push import Pusher
from .security import (
    RateLimiter,
    create_pairing_code,
    redeem_pairing_code,
    verify_token,
)

STATIC = Path(__file__).parent / "static"


class ChatIn(BaseModel):
    message: str = Field(min_length=1, max_length=20000)
    conversation_id: str | None = None


class DecisionIn(BaseModel):
    approve: bool


class MemoryIn(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    kind: str = "fact"
    importance: int = 3


class FeedbackIn(BaseModel):
    conversation_id: str
    rating: int
    note: str = ""


class AutomationIn(BaseModel):
    name: str
    schedule: str
    prompt: str
    enabled: bool = True


class DeviceIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    kind: str = Field(pattern="^(webhook|home_assistant)$")
    url: str | None = None
    base_url: str | None = None
    token_env: str | None = None
    actions: list[str] = []


class PairIn(BaseModel):
    code: str
    device_name: str = Field(min_length=1, max_length=60)


class NeedIn(BaseModel):
    status: str = Field(pattern="^(done|dismissed)$")


class IndexRootIn(BaseModel):
    path: str = Field(min_length=1, max_length=1000)


class PushSubIn(BaseModel):
    subscription: dict


class SkillDecisionIn(BaseModel):
    status: str = Field(pattern="^(active|rejected|proposed)$")


def create_app(settings: Settings | None = None, brain: Brain | None = None, start_scheduler: bool = True):
    settings = settings or Settings()
    settings.ensure_dirs()
    db = brain.db if brain else DB(settings.db_path)
    brain = brain or Brain(db, settings)
    scheduler = Scheduler(brain)
    pusher = Pusher(db, settings.data_dir)

    # 실시간 이벤트: 알림이 생기면 연결된 모든 기기 화면에 즉시 전달
    subscribers: set = set()  # (이벤트 루프, asyncio.Queue)
    sub_lock = threading.Lock()

    def broadcast(title: str, body: str) -> None:
        ev = {"type": "notify", "title": title, "body": body}
        with sub_lock:
            for loop, q in list(subscribers):
                try:
                    loop.call_soon_threadsafe(q.put_nowait, ev)
                except RuntimeError:  # 닫힌 루프
                    pass

    db.listeners.append(broadcast)
    limiter = RateLimiter(settings.rate_limit_per_minute)
    pair_limiter = RateLimiter(5)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if start_scheduler:
            scheduler.start()
            brain.files.start_background()
        yield
        scheduler.stop()
        brain.files.stop()

    app = FastAPI(title="AURA", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.brain = brain
    app.state.scheduler = scheduler

    # 휴대폰 앱(Capacitor)은 앱 안에 내장된 화면에서 서버로 요청한다.
    # 인증은 쿠키가 아닌 Bearer 토큰이므로, 앱 출처만 허용하면 충분히 안전하다.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["capacitor://localhost", "http://localhost", "https://localhost"],
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self'; img-src 'self' data:; style-src 'self'; script-src 'self'; "
            "connect-src 'self'; frame-ancestors 'none'; base-uri 'none'"
        )
        resp.headers["X-Content-Type-Options"] = "nosniff"
        resp.headers["X-Frame-Options"] = "DENY"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["Permissions-Policy"] = "camera=(), geolocation=(), microphone=(self)"
        return resp

    def auth(request: Request) -> dict:
        ip = request.client.host if request.client else "?"
        header = request.headers.get("authorization", "")
        token = header[7:] if header.lower().startswith("bearer ") else None
        row = verify_token(db, token)
        if not row:
            db.audit("anonymous", "auth.failed", {"ip": ip, "path": request.url.path})
            raise HTTPException(401, "인증 필요")
        if not limiter.allow(row["id"]):
            raise HTTPException(429, "요청이 너무 많습니다")
        return row

    # ---------------- 정적 파일 (PWA) ----------------
    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    @app.get("/sw.js")
    def sw():
        return FileResponse(STATIC / "sw.js", media_type="application/javascript")

    @app.get("/manifest.webmanifest")
    def manifest():
        return FileResponse(STATIC / "manifest.webmanifest", media_type="application/manifest+json")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    @app.get("/api/health")
    def health():
        return {"ok": True, "app": "aura"}

    # ---------------- 기기 연결 ----------------
    @app.post("/api/pair")
    def pair(body: PairIn, request: Request):
        ip = request.client.host if request.client else "?"
        if not pair_limiter.allow(ip):
            raise HTTPException(429, "잠시 후 다시 시도하세요")
        token = redeem_pairing_code(db, body.code.strip(), body.device_name)
        if not token:
            raise HTTPException(403, "코드가 틀렸거나 만료되었습니다")
        db.notify("새 기기 연결됨", body.device_name)
        return {"token": token}

    @app.post("/api/pairing-code")
    def pairing_code(user=Depends(auth)):
        return {"code": create_pairing_code(db), "expires_in": 300}

    @app.get("/api/tokens")
    def tokens(user=Depends(auth)):
        rows = db.query("SELECT id, name, created, last_used, revoked FROM tokens ORDER BY created")
        return [{**r, "current": r["id"] == user["id"]} for r in rows]

    @app.delete("/api/tokens/{tid}")
    def revoke(tid: str, user=Depends(auth)):
        db.execute("UPDATE tokens SET revoked=1 WHERE id=?", (tid,))
        db.audit(user["name"], "token.revoked", {"id": tid})
        return {"ok": True}

    # ---------------- 대화 ----------------
    @app.get("/api/status")
    def status(user=Depends(auth)):
        return {
            "device": user["name"],
            "model": brain.model_label(),
            "memories": db.one("SELECT COUNT(*) n FROM memories")["n"],
            "automations": db.one("SELECT COUNT(*) n FROM automations WHERE enabled=1")["n"],
            "devices": db.one("SELECT COUNT(*) n FROM devices")["n"],
            "pending_approvals": len(brain.pending_approvals()),
            "needs": len(brain.needs.open()),
            "unread": db.one("SELECT COUNT(*) n FROM notifications WHERE read=0")["n"],
        }

    KEY_NEED = "Claude API 키를 확인해 주세요"
    from .needs import LOCAL_HOW, LOCAL_NEED

    def ai_error(e: Exception) -> tuple[str, str]:
        """AI 호출 오류를 사람이 알아들을 수 있는 말로 바꾸고, 키 문제면 즉시 요청을 연다."""
        raw = f"{type(e).__name__}: {e}"
        db.audit("system", "chat.error", raw)
        from .local_ai import LocalAIError

        if isinstance(e, LocalAIError):
            loc = brain.local
            if e.code == "no_server":
                brain.needs.request(LOCAL_NEED, LOCAL_HOW, "setting", source="chat")
                return "🖥 내 PC의 AI(Ollama)가 아직 없거나 꺼져 있어요.\n" + LOCAL_HOW, "local_ai"
            if e.code == "no_model" and loc:
                started = loc.pull_async(db.notify)
                pct = (loc.pulling or {}).get("percent", 0)
                return ("📥 AI 모델을 처음 한 번 내려받고 있어요"
                        + ("" if started else f" ({pct}%)")
                        + ". 끝나면 알림을 드릴게요. 그 뒤로는 무료로 대화할 수 있습니다."), "local_pull"
            return "⚠ 내 PC의 AI 오류: " + str(e), "error"
        low = raw.lower()
        if ("authentication" in low or "api_key" in low or "401" in raw or "invalid x-api-key" in low):
            missing = "could not resolve authentication" in low
            msg = ("Claude API 키가 아직 설정되지 않았어요." if missing else
                   "Claude API 키가 올바르지 않거나 만료되었어요.")
            how = ("윈도우 앱: 작업 표시줄 트레이의 AURA 아이콘 → 설정… → 'Claude API 키'에 sk-ant-… 키를 넣고 "
                   "'저장하고 다시 시작'을 눌러 주세요. 키는 console.anthropic.com → API Keys에서 만듭니다.")
            brain.needs.request(KEY_NEED, msg + " " + how, "credential", source="chat")
            return f"🔑 {msg}\n{how}", "api_key"
        if "ratelimit" in low or "429" in raw:
            return "⏳ Claude 사용량 한도에 걸렸어요. 잠시 후 다시 시도해 주세요.", "rate_limit"
        if "credit" in low or "billing" in low:
            return "💳 Claude API 잔액(크레딧)이 부족해요. console.anthropic.com → Billing에서 충전해 주세요.", "billing"
        if "connection" in low or "timeout" in low:
            return "🌐 Claude 서버에 연결하지 못했어요. 인터넷 연결을 확인해 주세요.", "network"
        return f"AI 호출 실패: {raw}", "error"

    def ai_ok() -> None:
        brain.needs.auto_close(KEY_NEED)
        brain.needs.auto_close(LOCAL_NEED)

    @app.post("/api/chat")
    def chat(body: ChatIn, user=Depends(auth)):
        try:
            res = brain.chat(body.conversation_id, body.message, actor=user["name"])
        except Exception as e:
            msg, _code = ai_error(e)
            raise HTTPException(502, msg)
        ai_ok()
        return res

    @app.post("/api/chat/stream")
    def chat_stream(body: ChatIn, user=Depends(auth)):
        """한 줄에 JSON 하나(NDJSON)씩: text / tool / round / done / error 이벤트."""
        q: queue.Queue = queue.Queue()

        def work():
            try:
                res = brain.chat(body.conversation_id, body.message, actor=user["name"], emit=q.put)
                ai_ok()
                q.put({"type": "done", **res})
            except Exception as e:
                msg, code = ai_error(e)
                q.put({"type": "error", "error": msg, "code": code})

        threading.Thread(target=work, daemon=True).start()

        def gen():
            while True:
                ev = q.get()
                yield json.dumps(ev, ensure_ascii=False) + "\n"
                if ev["type"] in ("done", "error"):
                    return

        return StreamingResponse(gen(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/conversations")
    def conversations(user=Depends(auth)):
        return db.query(
            "SELECT id, title, updated, pending IS NOT NULL AS waiting FROM conversations "
            "WHERE id NOT LIKE 'auto-%' ORDER BY updated DESC LIMIT 100"
        )

    @app.get("/api/conversations/{cid}")
    def conversation(cid: str, user=Depends(auth)):
        conv = db.get_conversation(cid)
        if not conv:
            raise HTTPException(404)
        view = []
        for m in conv["messages"]:
            if isinstance(m["content"], str):
                view.append({"role": m["role"], "text": m["content"]})
                continue
            texts = [b.get("text", "") for b in m["content"] if b.get("type") == "text"]
            tools = [b["name"] for b in m["content"] if b.get("type") == "tool_use"]
            if texts or tools:
                view.append({"role": m["role"], "text": "\n\n".join(t for t in texts if t), "tools": tools})
        return {"id": cid, "title": conv["title"], "messages": view,
                "approvals": brain.pending_approvals(cid)}

    @app.delete("/api/conversations/{cid}")
    def delete_conversation(cid: str, user=Depends(auth)):
        db.execute("DELETE FROM conversations WHERE id=?", (cid,))
        db.execute("UPDATE approvals SET status='cancelled' WHERE conversation_id=? AND status='pending'", (cid,))
        return {"ok": True}

    # ---------------- 승인 ----------------
    @app.get("/api/approvals")
    def approvals(user=Depends(auth)):
        return brain.pending_approvals()

    @app.post("/api/approvals/{aid}")
    def decide(aid: str, body: DecisionIn, user=Depends(auth)):
        try:
            return brain.resolve(aid, body.approve, actor=user["name"])
        except KeyError as e:
            raise HTTPException(404, str(e))

    # ---------------- 기억/학습 ----------------
    @app.get("/api/memories")
    def memories(user=Depends(auth)):
        return brain.memory.all()

    @app.post("/api/memories")
    def add_memory(body: MemoryIn, user=Depends(auth)):
        return {"id": brain.memory.add(body.content, body.kind, body.importance)}

    @app.delete("/api/memories/{mid}")
    def del_memory(mid: str, user=Depends(auth)):
        return {"ok": brain.memory.delete(mid)}

    @app.post("/api/feedback")
    def feedback(body: FeedbackIn, user=Depends(auth)):
        brain.memory.record_feedback(body.conversation_id, body.rating, body.note)
        learning = body.rating < 0 and scheduler.reflect_soon()  # 싫어한 응답은 바로 돌아보고 배운다
        return {"ok": True, "learning": learning}

    # ---------------- AURA의 요청함 ----------------
    @app.get("/api/needs")
    def needs(user=Depends(auth)):
        return brain.needs.open()

    @app.post("/api/needs/{nid}")
    def resolve_need(nid: str, body: NeedIn, user=Depends(auth)):
        brain.needs.resolve(nid, body.status)
        return {"ok": True}

    @app.post("/api/needs-check")
    def needs_check(user=Depends(auth)):
        return {"opened": brain.needs.run_checks(brain)}

    @app.get("/api/events")
    async def events(user=Depends(auth)):
        """실시간 이벤트 스트림 (NDJSON). 20초마다 생존 신호. 연결이 끊기면 즉시 정리된다."""
        import asyncio

        entry = (asyncio.get_running_loop(), asyncio.Queue())
        with sub_lock:
            subscribers.add(entry)

        async def gen():
            try:
                yield json.dumps({"type": "hello"}) + "\n"
                while True:
                    try:
                        ev = await asyncio.wait_for(entry[1].get(), timeout=20)
                    except asyncio.TimeoutError:
                        ev = {"type": "ping"}
                    yield json.dumps(ev, ensure_ascii=False) + "\n"
            finally:
                with sub_lock:
                    subscribers.discard(entry)

        return StreamingResponse(gen(), media_type="application/x-ndjson",
                                 headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    # ---------------- 자동화 ----------------
    @app.get("/api/automations")
    def automations(user=Depends(auth)):
        return db.query("SELECT * FROM automations ORDER BY name")

    @app.post("/api/automations")
    def add_automation(body: AutomationIn, user=Depends(auth)):
        try:
            nxt = sched.next_run(body.schedule).timestamp()
        except sched.ScheduleError as e:
            raise HTTPException(400, str(e))
        aid = new_id()
        db.execute(
            "INSERT INTO automations (id, name, schedule, prompt, enabled, next_run) VALUES (?,?,?,?,?,?)",
            (aid, body.name, body.schedule, body.prompt, int(body.enabled), nxt),
        )
        db.audit(user["name"], "automation.created", body.model_dump())
        return {"id": aid}

    @app.patch("/api/automations/{aid}")
    def toggle_automation(aid: str, body: dict[str, Any], user=Depends(auth)):
        if "enabled" in body:
            db.execute("UPDATE automations SET enabled=? WHERE id=?", (int(bool(body["enabled"])), aid))
        return {"ok": True}

    @app.delete("/api/automations/{aid}")
    def del_automation(aid: str, user=Depends(auth)):
        db.execute("DELETE FROM automations WHERE id=?", (aid,))
        db.audit(user["name"], "automation.deleted", {"id": aid})
        return {"ok": True}

    @app.post("/api/automations/{aid}/run")
    def run_automation(aid: str, user=Depends(auth)):
        a = db.one("SELECT * FROM automations WHERE id=?", (aid,))
        if not a:
            raise HTTPException(404)
        return {"result": scheduler.run_one(a)}

    # ---------------- 장치 ----------------
    @app.get("/api/devices")
    def devices(user=Depends(auth)):
        rows = db.query("SELECT * FROM devices ORDER BY name")
        for r in rows:
            r["config"] = json.loads(r["config"])
        return rows

    @app.post("/api/devices")
    def add_device(body: DeviceIn, user=Depends(auth)):
        cfg = {"actions": body.actions, "token_env": body.token_env}
        if body.kind == "webhook":
            if not body.url:
                raise HTTPException(400, "url 필요")
            cfg["url"] = body.url
        else:
            if not body.base_url:
                raise HTTPException(400, "base_url 필요")
            cfg["base_url"] = body.base_url
        try:
            db.execute(
                "INSERT INTO devices (id, name, kind, config, created) VALUES (?,?,?,?,?)",
                (new_id(), body.name, body.kind, json.dumps(cfg), time.time()),
            )
        except Exception:
            raise HTTPException(409, "같은 이름의 장치가 있습니다")
        db.audit(user["name"], "device.added", {"name": body.name, "kind": body.kind})
        return {"ok": True}

    @app.delete("/api/devices/{did}")
    def del_device(did: str, user=Depends(auth)):
        db.execute("DELETE FROM devices WHERE id=?", (did,))
        return {"ok": True}

    # ---------------- 기능(스킬) ----------------
    @app.get("/api/skills")
    def skills(user=Depends(auth)):
        rows = db.query("SELECT * FROM skills ORDER BY created DESC")
        for r in rows:
            r["spec"] = json.loads(r["spec"])
        return rows

    @app.post("/api/skills/{sid}")
    def decide_skill(sid: str, body: SkillDecisionIn, user=Depends(auth)):
        db.execute("UPDATE skills SET status=? WHERE id=?", (body.status, sid))
        db.audit(user["name"], "skill." + body.status, {"id": sid})
        return {"ok": True}

    # ---------------- 알림/감사 ----------------
    @app.get("/api/notifications")
    def notifications(user=Depends(auth)):
        return db.query("SELECT * FROM notifications ORDER BY created DESC LIMIT 50")

    @app.post("/api/notifications/read")
    def mark_read(user=Depends(auth)):
        db.execute("UPDATE notifications SET read=1")
        return {"ok": True}

    # ---------------- PC 자료 색인 ----------------
    @app.get("/api/index")
    def index_stats(user=Depends(auth)):
        return brain.files.stats()

    @app.post("/api/index/roots")
    def index_add(body: IndexRootIn, user=Depends(auth)):
        try:
            return {"id": brain.files.add_root(body.path)}
        except ValueError as e:
            raise HTTPException(400, str(e))

    @app.delete("/api/index/roots/{rid}")
    def index_remove(rid: str, user=Depends(auth)):
        brain.files.remove_root(rid)
        return {"ok": True}

    @app.post("/api/index/rescan")
    def index_rescan(user=Depends(auth)):
        return brain.files.scan()

    @app.get("/api/index/search")
    def index_search(q: str, user=Depends(auth)):
        return brain.files.search(q)

    # ---------------- 자기 성찰 (자동 업그레이드) ----------------
    @app.get("/api/reflect")
    def reflect_status(user=Depends(auth)):
        return json.loads(db.kv_get("last_reflect") or "null")

    @app.post("/api/reflect")
    def reflect_now(user=Depends(auth)):
        from .brain import reflect

        try:
            return reflect(brain)
        except Exception as e:
            raise HTTPException(502, f"성찰 실패: {type(e).__name__}: {e}")

    # ---------------- 푸시 알림 ----------------
    @app.get("/api/push/key")
    def push_key(user=Depends(auth)):
        return {"public_key": pusher.public_key(), "ntfy": bool(pusher.ntfy_topic)}

    @app.post("/api/push/subscribe")
    def push_subscribe(body: PushSubIn, user=Depends(auth)):
        try:
            pusher.subscribe(body.subscription, user["name"])
        except ValueError as e:
            raise HTTPException(400, str(e))
        db.audit(user["name"], "push.subscribed")
        return {"ok": True}

    @app.post("/api/push/test")
    def push_test(user=Depends(auth)):
        db.notify("테스트 알림", "AURA 푸시 알림이 정상 동작합니다.")
        return {"ok": True}

    # ---------------- 외부 서비스 연동 ----------------
    @app.get("/api/integrations")
    def integrations(user=Depends(auth)):
        return {
            "google": {"configured": integ.google_configured(), "connected": integ.google_connected(brain.ctx)},
            "github": {"configured": bool(os.environ.get("GITHUB_TOKEN"))},
            "push": {"webpush": pusher.webpush_available, "ntfy": bool(pusher.ntfy_topic)},
            "peers": [{"name": p.name, "model": p.model, "local": p.local} for p in configured_peers()],
        }

    @app.post("/api/google/start")
    def google_start(request: Request, user=Depends(auth)):
        if not integ.google_configured():
            raise HTTPException(400, "GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET 환경변수를 먼저 설정하세요")
        redirect = f"http://127.0.0.1:{settings.port}/api/google/callback"
        return {"url": integ.google_auth_url(brain.ctx, redirect)}

    @app.get("/api/google/callback")
    def google_callback(state: str = "", code: str = "", error: str = ""):
        # 브라우저 리다이렉트라 토큰 인증 대신 1회용 state(+PKCE)로 보호한다
        if error:
            msg = f"연결 취소됨: {error}"
        else:
            try:
                integ.google_finish(brain.ctx, state, code)
                db.notify("Google 연결됨", "Gmail·캘린더를 사용할 수 있습니다")
                msg = "Google 연결 완료! 이 창을 닫고 AURA로 돌아가세요."
            except Exception as e:
                msg = f"연결 실패: {e}"
        from html import escape

        return HTMLResponse(f"<!doctype html><meta charset=utf-8><title>AURA</title>"
                            f"<link rel=stylesheet href=/static/style.css><section class=login>"
                            f"<h2>{escape(msg)}</h2></section>")

    @app.delete("/api/google")
    def google_disconnect(user=Depends(auth)):
        integ.google_disconnect(brain.ctx)
        return {"ok": True}

    @app.get("/api/audit")
    def audit(user=Depends(auth)):
        return db.query("SELECT * FROM audit ORDER BY id DESC LIMIT 200")

    @app.exception_handler(HTTPException)
    async def http_exc(request: Request, exc: HTTPException):
        return JSONResponse({"error": exc.detail}, status_code=exc.status_code)

    return app
