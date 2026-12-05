# -*- coding: utf-8 -*-
"""AI 운용 보조(TPCS 도우미) 화면부 연결: 엔진에서 상황을 모아 ifps_ems_rt.agent 로 판단하고, 결과를 스냅샷 · 기록에 내보내며, 질문과 운용자 판단(채택 · 보류)을 받는다.

- 판단은 수집 주기 끝(_post_scan)에서 agent.period_s(기본 5초)마다 한 번. 장비에 지령을 보내지 않는다.
- 새 권고 · 더 급해진 권고는 상황 기록(rt.note, 감사 기록)에 'AI 도우미'로 남긴다. 운용자의 채택 · 보류도 이름과 함께 남는다.
- 보류한 권고는 agent.mute_min(기본 30분) 동안 감춘다. 그 사이 더 급해지면 다시 보인다.
- 요청: POST /api/agent {op: ask, q} | {op: feedback, id, verdict: adopt | dismiss} (운용자). 보기는 스냅샷의 agent.
설정(runtime.json 의 agent): enabled, period_s, mute_min, horizon_h(예측 지평), plan_h(발전기 준비 권고 시각), supply_lead_h(보급 소요 시간), chatter_n · chatter_min(되풀이 경보 판정).
"""
import json, os, time
from .. import agent, fleet
from . import autodev, fuelwatch

DEFAULTS = {"enabled": True, "period_s": 5.0, "mute_min": 30.0, "horizon_h": 6.0, "plan_h": 3.0, "supply_lead_h": 4.0, "chatter_n": 4, "chatter_min": 30.0}
RANGE = {"period_s": (1, 600), "mute_min": (0, 1440), "horizon_h": (1, 24), "plan_h": (0.5, 24), "supply_lead_h": (0, 72), "chatter_n": (2, 100), "chatter_min": (1, 1440)}
STATIC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")


def check(c, bad):
    """설정 검사(cfgedit.check_runtime 이 부른다)."""
    if c is None: return
    if not isinstance(c, dict): bad.append("agent: 객체여야 함"); return
    if "enabled" in c and not isinstance(c["enabled"], bool): bad.append("agent.enabled: true 또는 false")
    for k, (lo, hi) in RANGE.items():
        v = c.get(k)
        if k in c and not (isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi): bad.append(f"agent.{k}: {lo}~{hi} 범위의 숫자")


class AgentWatch:
    def __init__(self, eng):
        self.cfg = dict(DEFAULTS, **(eng.cfg.get("agent") or {})); self.items = []; self.line = ""; self.t = 0.0
        self.seen = {}; self.mute = {}; self.kb = None; self._g = None; self.t_auto_off = None; self.n_ask = 0

    # ── 상황 모으기
    def context(self, eng, k=None):
        rt = eng.rt; alarms = eng.alarms.snapshot()[0]; now = time.time()
        if eng.auto: self.t_auto_off = None
        elif self.t_auto_off is None: self.t_auto_off = now
        with eng.fc_lock: fc = eng.fc_cache                                             # 예측은 읽기만 한다(계산을 일으키지 않는다)
        g1 = getattr(rt, "_g1_kwh", lambda: 0.0)() or 0.0
        return dict(self.cfg, now=now, kpi=k or eng.kpi(), mode=rt.mode, auto=eng.auto, auto_off_min=0.0 if self.t_auto_off is None else (now - self.t_auto_off) / 60.0,
                    alarms=alarms, journal=eng.alarms.journal(300), unack=sum(1 for a in alarms if not a["acked"]), links=dict(rt.lm.state),
                    absent=[n for n in rt.links if autodev.absent(eng, n)], forming=[n for kd in ("ESS", "DG") for n in rt.fleet.installed(kd) if n in rt.links],
                    forecast=fc if isinstance(fc, dict) else None, ess_kwh=rt.site.ess_kwh * max(1, rt.fleet.n("ESS")) + g1,
                    fuel=fuelwatch.status(eng), fuel_warn_h=float(eng.fuel_cfg.get("warn_h", 8.0)), n1=(eng.ringw.status() or {}).get("n1"),
                    guides=self._guides(), manual={n: d.manual for n, d in rt.dev.items() if not fleet.is_slot(n) or n in rt.fleet.ever}, shed=sorted(rt.shedder.mine))

    # ── 주기 판단
    def step(self, eng, k=None):
        now = time.time()
        if not self.cfg["enabled"] or now - self.t < float(self.cfg["period_s"]): return
        self.t = now; ctx = self.context(eng, k); items = agent.diagnose(ctx)
        for x in items:
            prev = self.seen.get(x["id"])
            if prev is None or agent.LEVEL[x["level"]] < agent.LEVEL[prev]:
                eng.rt.note("AI 도우미", f"[{agent.LEVEL_KO[x['level']]}] {x['title']} — {x['why'][0]}")
                m = self.mute.get(x["id"])
                if m and agent.LEVEL[x["level"]] < agent.LEVEL[m[1]]: self.mute.pop(x["id"], None)      # 더 급해지면 보류를 푼다
            self.seen[x["id"]] = x["level"]
        gone = set(self.seen) - {x["id"] for x in items}
        for i in gone: self.seen.pop(i, None)
        self.items = items; self.line = agent.summary(ctx, items)

    def view(self):
        """스냅샷에 실을 것: 요약 한 줄, 보류하지 않은 권고, 등급별 수."""
        now = time.time(); show = [x for x in self.items if not (x["id"] in self.mute and self.mute[x["id"]][0] > now)]
        return {"on": bool(self.cfg["enabled"]), "line": self.line, "t": self.t, "items": show, "muted": len(self.items) - len(show),
                "n": {lv: sum(1 for x in show if x["level"] == lv) for lv in agent.LEVEL}}

    def _guides(self):
        """조치 안내 항목(경보 열쇠 앞머리 → 점검 순서). 처음 한 번 읽어 둔다."""
        if self._g is None:
            try:
                with open(os.path.join(STATIC, "troubleshoot.json"), encoding="utf-8") as fh: self._g = [{k: it.get(k) for k in ("id", "match", "title", "meaning", "steps")} for it in json.load(fh).get("items", [])]
            except (OSError, ValueError): self._g = []
        return self._g

    # ── 질문 · 운용자 판단
    def _kb(self):
        if self.kb is None:
            docs = []
            for f in ("manual.json", "troubleshoot.json"):
                try:
                    with open(os.path.join(STATIC, f), encoding="utf-8") as fh: docs.append(json.load(fh))
                except (OSError, ValueError): docs.append({})
            self.kb = agent.build_kb(*docs)
        return self.kb

    def ask(self, eng, q, who):
        ctx = self.context(eng); r = agent.answer(q, ctx, self.items or agent.diagnose(ctx), self._kb()); self.n_ask += 1
        eng.rt.note("AI 도우미", f"질문: {str(q)[:80]}", actor=who); return dict(r, ok=True)

    def feedback(self, eng, i, verdict, who):
        x = next((x for x in self.items if x["id"] == i), None)
        if x is None: return {"ok": False, "why": "이미 사라진 권고입니다"}
        if verdict not in ("adopt", "dismiss"): return {"ok": False, "why": "판단 값 오류"}
        if verdict == "dismiss": self.mute[i] = (time.time() + 60.0 * float(self.cfg["mute_min"]), x["level"])
        eng.rt.note("AI 도우미", f"권고 {'채택' if verdict == 'adopt' else '보류'}: {x['title']}", actor=who)
        return {"ok": True, "agent": self.view()}


def http_post(eng, b, sess):
    """POST /api/agent — 운용자 이상."""
    w = getattr(eng, "agentw", None)
    if w is None or not w.cfg["enabled"]: return {"ok": False, "why": "AI 도우미가 꺼져 있습니다(runtime.json 의 agent.enabled)"}
    with eng.lock:
        if b.get("op") == "ask": return w.ask(eng, b.get("q", ""), sess["name"])
        if b.get("op") == "feedback": return w.feedback(eng, b.get("id"), b.get("verdict"), sess["name"])
        return {"ok": True, "agent": w.view()}
