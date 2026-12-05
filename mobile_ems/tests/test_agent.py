# -*- coding: utf-8 -*-
"""AI 운용 보조(TPCS 도우미): 근본 원인 묶기, 예측 기반 권고, 질의 응답, 화면부 연결(가상 장치)."""
import json, os, shutil, sys, tempfile, time, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
from ifps_ems_rt import agent                               # noqa: E402
from ifps_ems_rt.hmi import agentwatch, cfgedit              # noqa: E402


def ctx(**kw):
    base = {"now": 1000.0, "mode": "island", "auto": True, "kpi": {"load": 120.0, "pv": 20.0, "soc": 40.0, "soc_lo": 20.0, "dg": 0.0, "fc": 0.0, "dg_run": 0, "reserve_margin": 10.0, "h2": 300.0, "h2_h": 6.0},
            "alarms": [], "journal": [], "links": {}, "absent": [], "forming": ["ESS", "DG"], "fuel": [], "ess_kwh": 200.0, "horizon_h": 6, "plan_h": 3}
    base.update(kw); return base


def fc(load, pv):
    return {"ok": True, "load_hi": [load] * 96, "pv_lo": [pv] * 96}


class AgentRules(unittest.TestCase):
    def test_comm_loss_is_grouped_as_root_cause(self):
        al = [{"key": "q3.ESS.soc", "state": "ACT", "src": "ESS", "text": "ESS.soc 값 갱신 지연"}, {"key": "bus.plan", "state": "ACT", "src": "TPCS", "text": "모선 B 에 ESS 없음"},
              {"key": "soc.lo", "state": "ACT", "src": "PV", "text": "PV 출력 제한"}, {"key": "x", "state": "ACT", "src": "ESS2", "text": "ESS2 경보"}]
        r = agent.comm_roots(ctx(links={"ESS": "두절", "PV": "정상"}, alarms=al))
        self.assertEqual(len(r), 1); x = r[0]
        self.assertEqual((x["id"], x["level"], x["ref"]), ("comm.ESS", "urgent", "link"))                 # 모선 전압을 세우는 전원이라 긴급
        self.assertIn("2건", x["why"][1])                                                                  # ESS2 의 경보는 ESS 에서 번진 것이 아니다
        self.assertEqual(agent.comm_roots(ctx(links={"ESS2": "두절"}, absent=["ESS2"])), [])                # 미설치 자리는 알리지 않는다

    def test_ess_outlook_uses_conservative_forecast(self):
        o = agent.ess_outlook(ctx(forecast=fc(120.0, 20.0)))                                             # 쓸 수 있는 에너지 40 kWh, 모자라는 몫 100 kW → 0.4시간
        self.assertAlmostEqual(o["h"], 0.4, places=2); self.assertAlmostEqual(o["kwh"], 40.0)
        sunny = dict(ctx()["kpi"], load=10.0, pv=20.0)
        self.assertIsNone(agent.ess_outlook(ctx(kpi=sunny, forecast=fc(10.0, 20.0)))["h"])               # 태양광이 넉넉하면 지평 안에 닿지 않음
        self.assertAlmostEqual(agent.ess_outlook(ctx(kpi=sunny, forecast=fc(120.0, 20.0)))["h"], 0.9, places=2)   # 첫 30분은 지금 값(충전 중), 그 뒤 예측대로 줄어든다
        self.assertIsNone(agent.ess_outlook(ctx(forecast={"ok": False})))                                # 예측 없으면 판단하지 않는다

    def test_energy_plan_proposes_command_only_when_auto_is_off(self):
        on = agent.energy_plan(ctx(forecast=fc(120.0, 20.0)))
        self.assertEqual((on[0]["level"], on[0]["cmd"]), ("info", None))                                # 자동 제어가 맡는다 — 지령을 권하지 않는다
        off = agent.energy_plan(ctx(forecast=fc(120.0, 20.0), auto=False))
        self.assertEqual((off[0]["level"], off[0]["cmd"]["dev"], off[0]["cmd"]["cmd"]), ("urgent", "DG", "start"))
        self.assertEqual(agent.energy_plan(ctx(forecast=fc(120.0, 20.0), mode="grid")), [])             # 상전 연계 중에는 해당 없음
        self.assertEqual(agent.energy_plan(ctx(forecast=fc(120.0, 20.0), kpi=dict(ctx()["kpi"], dg_run=1))), [])   # 이미 돌고 있으면 해당 없음

    def test_supplies_reserve_and_operations(self):
        s = agent.supplies(ctx(fuel=[("DG", "이동형 디젤발전기", 30.0, 300.0, 5.0)], fuel_warn_h=8, supply_lead_h=4))
        self.assertEqual((s[0]["id"], s[0]["level"]), ("fuel.DG", "warn"))
        self.assertEqual(agent.supplies(ctx(fuel=[("DG", "디젤", 90.0, 900.0, 20.0)])), [])
        r = agent.reserve(ctx(auto=False, kpi=dict(ctx()["kpi"], reserve_margin=-30.0)))
        self.assertEqual(r[0]["cmd"]["dev"], "FC")
        o = {x["id"] for x in agent.operations(ctx(manual={"DG": True, "FC": False}, auto=False, auto_off_min=15, shed=["L3"], unack=12))}
        self.assertEqual(o, {"manual", "auto", "shed", "unack"})

    def test_chattering_and_diagnose_order(self):
        j = [{"t": 990.0 - i * 60, "ev": "재발생", "text": "PV.kw 값 갱신 지연"} for i in range(5)]
        self.assertEqual(len(agent.chattering(ctx(journal=j))), 1)
        items = agent.diagnose(ctx(links={"ESS": "두절"}, journal=j, manual={"DG": True}))
        self.assertEqual([x["level"] for x in items], sorted([x["level"] for x in items], key=agent.LEVEL.get))
        self.assertIn("권고", agent.summary(ctx(), items))

    def test_alarm_guides_skip_alarms_explained_by_comm_loss(self):
        g = [{"id": "cb_trip", "match": ["cb.trip."], "title": "차단기 트립", "meaning": "보호 장치가 차단기를 열었다", "steps": ["트립 원인을 본다", "절연을 잰다"]}]
        al = [{"key": "cb.trip.L2", "state": "ACT", "prio": 1, "src": "MTR", "text": "CB-L2 트립(51)"}, {"key": "q3.FC.kw", "state": "ACT", "prio": 1, "src": "FC", "text": "FC.kw 값 갱신 지연"},
              {"key": "soc.hi", "state": "ACT", "prio": 4, "src": "ESS", "text": "상한 근접"}]
        r = agent.alarm_guides(ctx(alarms=al, links={"FC": "두절"}, guides=g))
        self.assertEqual([(x["id"], x["level"], x["ref"], x["do"][0]) for x in r], [("alarm.cb.trip.L2", "urgent", "cb_trip", "트립 원인을 본다")])

    def test_answer_uses_state_and_documents(self):
        kb = agent.build_kb({"sections": [{"id": "fuel", "title": "연료 관리", "page": "overview", "blocks": [{"type": "h", "text": "연료 보충"}, {"type": "p", "text": "디젤 연료가 50% 이하이면 보충을 요청한다."}]}]},
                            {"items": [{"id": "link", "title": "장치 통신 두절", "meaning": "두 경로 모두 통신하지 못한다", "steps": ["랜선을 확인한다"]}]})
        a = agent.answer("연료 언제 보충해?", ctx(fuel=[("DG", "이동형 디젤발전기", 30.0, 300.0, 5.0)]), [], kb)
        self.assertTrue(any("이동형 디젤발전기" in x and "5.0시간" in x for x in a["lines"])); self.assertEqual(a["sources"][0]["id"], "fuel")
        b = agent.answer("통신이 끊겼어", ctx(), [], kb); self.assertEqual(b["sources"][0]["id"], "link")
        self.assertIn("질문을 적어", agent.answer("", ctx(), [], kb)["lines"][0])
        c = agent.answer("ESS 언제까지 버텨?", ctx(forecast=fc(120.0, 20.0)), [], kb); self.assertTrue(any("0.4시간" in x for x in c["lines"]))
        self.assertEqual(agent.answer("왜 경보가 떴어?", ctx(), [], kb)["sources"], [])                  # 상태를 묻는 말만 있으면 엉뚱한 절을 붙이지 않는다

    def test_config_check(self):
        bad = []; agentwatch.check({"enabled": "yes", "period_s": 0, "horizon_h": 6}, bad)
        self.assertEqual(len(bad), 2)
        cfg = json.load(open(os.path.join(ROOT, "config", "runtime.json"), encoding="utf-8")); self.assertEqual(cfgedit.check_runtime(cfg)[0], [])


class AgentLive(unittest.TestCase):
    """가상 장치에서: 통신을 끊으면 근본 원인 권고가 나오고, 보류하면 감춰지고, 질문에 답하며, 기록에 남는다. 지령은 보내지 않는다."""

    def test_live(self):
        from ifps_ems_rt.hmi.engine import Engine
        td = tempfile.mkdtemp(); os.makedirs(os.path.join(td, "config"))
        try:
            for f in ("runtime.json", "pointmap.csv"): shutil.copy(os.path.join(ROOT, "config", f), os.path.join(td, "config"))
            p = os.path.join(td, "config", "runtime.json"); cfg = json.loads(open(p, encoding="utf-8").read()); cfg["timeout_s"] = 0.3; cfg["agent"]["period_s"] = 1; cfg["auto"] = False
            json.dump(cfg, open(p, "w", encoding="utf-8"), ensure_ascii=False)
            e = Engine(p, sim=True); e.start(); time.sleep(3)
            n_cmd = len(e.rt.cmd.log); e.sim_action({"action": "mute", "target": "PV", "on": True}, "시험")
            for _ in range(20):
                time.sleep(1); v = e.agentw.view()
                if any(x["id"] == "comm.PV" for x in v["items"]): break
            self.assertTrue(any(x["id"] == "comm.PV" for x in v["items"]), v)
            r = agentwatch.http_post(e, {"op": "feedback", "id": "comm.PV", "verdict": "dismiss"}, {"name": "시험", "role": "operator"})
            self.assertTrue(r["ok"]); self.assertFalse(any(x["id"] == "comm.PV" for x in r["agent"]["items"])); self.assertGreaterEqual(r["agent"]["muted"], 1)
            a = agentwatch.http_post(e, {"op": "ask", "q": "지금 상태 어때?"}, {"name": "시험", "role": "operator"})
            self.assertTrue(a["ok"]); self.assertIn("ESS 충전율", a["lines"][0])
            self.assertIn("agent", e.snapshot()); self.assertTrue(any(x["kind"] == "AI 도우미" for x in e.rt.events))
            self.assertEqual(len(e.rt.cmd.log), n_cmd)                                                       # 자동 제어를 끈 채로 권고만 했다 — 지령이 하나도 나가지 않는다
            e.stop()
        finally: shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
