# -*- coding: utf-8 -*-
"""같은 종류 주 장치 여러 대의 자동 인식: 대응표 본뜨기, 합산, 빈 자리, 지령·설정값 분배, 화면용 자료."""
import os, shutil, sys, tempfile, time, unittest
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__))); sys.path.insert(0, ROOT)
from ifps_ems_rt import fleet, pointmap as pm              # noqa: E402
from ifps_ems_rt.hmi.engine import Engine                   # noqa: E402


class FleetUnitTest(unittest.TestCase):
    def test_kind_slot_and_pointmap_expand(self):
        self.assertEqual([fleet.kind(n) for n in ("DG", "DG2", "ESS3", "MTR", "GDG", "GDG2", "DG10")], ["DG", "DG", "ESS", None, None, None, None])
        self.assertEqual([fleet.is_slot(n) for n in ("DG", "DG2", "MTR")], [False, True, False])
        dev = {n: {} for n in ("DG", "FC", "ESS", "MTR", "ELZ", "PV", "GDG", "DG2", "FC2")}; pts = pm.load(os.path.join(ROOT, "config", "pointmap.csv"), dev); tags = {p["tag"]: p for p in pts}
        self.assertEqual((tags["DG2.kw"]["device"], tags["DG2.kw"]["addr"], tags["DG2.cmd"]["rw"]), ("DG2", tags["DG.kw"]["addr"], "w"))      # 주소는 같고 장치만 다르다
        self.assertNotIn("FC2.nm3", tags); self.assertEqual(sum(1 for p in pts if p["tag"] == "H2.nm3"), 1); self.assertEqual(pm.validate(pts, dev), [])   # 공용 계측은 본뜨지 않는다
        self.assertEqual(len(fleet.expand(pts, dev)), len(pts))                                                                     # 이미 줄이 있으면 다시 넣지 않는다

    def test_seen_units_survive_restart(self):
        """인식한 장치는 재기동 뒤에도 기억한다: 그사이 고장 난 장치가 '미설치'로 낮춰지지 않는다. 철수 처리(forget)한 장치는 잊는다."""
        td = tempfile.mkdtemp(); path = os.path.join(td, "seen.json")
        try:
            f = fleet.Fleet(["DG", "DG2", "ESS", "MTR"]); f.restore(path); self.assertEqual(f.ever, set())                     # 파일이 없으면 처음 켠 것과 같다
            f.merge({"DG": {"DG.kw": 1.0}, "DG2": {"DG2.kw": 2.0}, "ESS": None}, {}, {}, lambda t, ok: None); f.ever.add("MTR"); f.store()
            g = fleet.Fleet(["DG", "DG2", "ESS", "MTR"]); g.restore(path); self.assertEqual(g.ever, {"DG", "DG2", "MTR"}); self.assertFalse(g.empty("DG2"))   # 묶지 않는 장치(MTR)도 기억한다
            g.forget("DG2"); h = fleet.Fleet(["DG", "DG2", "ESS", "MTR"]); h.restore(path); self.assertEqual(h.ever, {"DG", "MTR"}); self.assertTrue(h.empty("DG2"))
            k = fleet.Fleet(["DG", "ESS"]); k.restore(path); self.assertEqual(k.ever, {"DG"})                                   # 설정에서 뺀 장치는 되살리지 않는다
            with open(path, "w", encoding="utf-8") as fh: fh.write("{깨진 파일")
            m = fleet.Fleet(["DG"]); m.restore(path); self.assertEqual(m.ever, set())                                           # 깨진 파일은 무시한다
            n = fleet.Fleet(["DG"]); n.keep = False; n.restore(os.path.join(td, "none.json")); n.merge({"DG": {"DG.kw": 1.0}}, {}, {}, lambda t, ok: None); self.assertFalse(os.path.exists(os.path.join(td, "none.json")))   # 가상 장치 모드는 남기지 않는다
        finally: shutil.rmtree(td, ignore_errors=True)

    def test_comm_loss_keeps_installed_units(self):
        """통신이 끊긴 장치도 '가져온 장치'로 남는다: 모선 구성 점검이 통신 두절을 '전원 없음'으로 보지 않는다(Rev73)."""
        f = fleet.Fleet(["ESS", "ESS2", "DG"]); val = {}; mark = lambda t, ok: None
        self.assertEqual((f.installed("ESS"), f.installed("MTR")), (["ESS"], ["MTR"]))                                      # 아직 읽기 전 · 묶지 않는 종류는 이름 그대로
        f.merge({"ESS": {"ESS.kw": 1.0}, "ESS2": {"ESS2.kw": 2.0}, "DG": {"DG.kw": 0.0}}, {}, val, mark)
        f.merge({"ESS": None, "ESS2": None, "DG": {"DG.kw": 0.0}}, {"ESS": "두절", "ESS2": "두절"}, val, mark)
        self.assertEqual((f.live_now["ESS"], f.installed("ESS"), f.installed("DG")), ([], ["ESS", "ESS2"], ["DG"]))
        f.keep = False; f.forget("ESS2"); self.assertEqual(f.installed("ESS"), ["ESS"])                                     # 철수 처리한 장치는 빠진다

    def test_returned_minor_alarm_leaves_the_list(self):
        """복귀한 뒤 확인하지 않은 보통 · 참고 경보는 정한 시간이 지나면 목록에서 내리고 일지에 남긴다. 긴급 · 중요와 사건 경보는 확인할 때까지 둔다(Rev73)."""
        from ifps_ems_rt.hmi.alarmmgr import AlarmManager
        A = AlarmManager(); A.rtn_hold_s = 0.2
        A.set("a", True, 3, "TPCS", "보통"); A.set("b", True, 2, "ESS", "중요"); A.event(3, "TPCS", "사건"); A.set("a", False, 3, "TPCS", "보통"); A.set("b", False, 2, "ESS", "중요")
        self.assertEqual({x["key"]: x["state"] for x in A.snapshot()[0] if not x["key"].startswith("evt.")}, {"a": "RTN", "b": "RTN"})
        time.sleep(0.3); A.set("a", False, 3, "TPCS", "보통"); A.set("b", False, 2, "ESS", "중요")
        keys = [x["key"] for x in A.snapshot()[0]]; self.assertNotIn("a", keys); self.assertIn("b", keys); self.assertTrue(any(k.startswith("evt.") for k in keys))
        self.assertEqual(A.journal(1)[0]["ev"], "자동 정리")
        A.rtn_hold_s = 0; A.set("c", True, 4, "TPCS", "참고"); A.set("c", False, 4, "TPCS", "참고"); A.set("c", False, 4, "TPCS", "참고"); self.assertIn("c", [x["key"] for x in A.snapshot()[0]])      # 0 이면 확인할 때까지 둔다

    def test_missed_poll_keeps_the_last_total(self):
        """여러 대 가운데 한 대를 한 주기 못 읽으면 직전 합계를 둔다(첫 장치의 값만 합계 자리에 남지 않는다)."""
        f = fleet.Fleet(["ESS", "ESS2"]); val = {}; st = {}; mark = lambda t, ok: None
        f.merge({"ESS": {"ESS.kw": 100.0, "ESS.soc": 80.0, "ESS.status": 1.0}, "ESS2": {"ESS2.kw": 120.0, "ESS2.soc": 20.0, "ESS2.status": 1.0}}, st, val, mark)
        self.assertEqual((val["ESS.kw"], val["ESS.soc"]), (220.0, 50.0))
        val.update({"ESS.kw": 100.0, "ESS.soc": 80.0}); f.merge({"ESS": {"ESS.kw": 100.0, "ESS.soc": 80.0, "ESS.status": 1.0}, "ESS2": None}, st, val, mark)      # 수집이 첫 장치 값을 종류 이름으로 넣은 뒤
        self.assertEqual((val["ESS.kw"], val["ESS.soc"]), (220.0, 50.0))
        val.update({"ESS.kw": 100.0}); flags = {}; f.merge({"ESS": {"ESS.kw": 100.0, "ESS.soc": 80.0}, "ESS2": {"ESS2.soc": 20.0}}, st, val, lambda t, ok: flags.__setitem__(t, ok), {"ESS2.kw"})
        self.assertEqual(val["ESS.kw"], 220.0); self.assertIs(flags["ESS.kw"], False)                       # 범위 밖 점이 낀 합계도 직전 값(품질 표시)
        st["ESS2"] = "두절"; val.update({"ESS.kw": 100.0}); f.merge({"ESS": {"ESS.kw": 100.0, "ESS.soc": 80.0}, "ESS2": None}, st, val, mark); self.assertEqual(val["ESS.kw"], 100.0)   # 두절로 판정되면 남은 장치만

    def test_config_check_blocks_unsafe_values(self):
        import json
        from ifps_ems_rt.hmi import cfgedit
        cfg = json.load(open(os.path.join(ROOT, "config", "runtime.json"), encoding="utf-8")); bad, warn = cfgedit.check_runtime(cfg); self.assertEqual(bad, [])
        self.assertTrue(any("done_s" in w for w in warn))
        c = json.loads(json.dumps(cfg)); c["devices"]["DG"]["paths"][0][0] = "10.9.9.9"; self.assertTrue(any("허용 대역" in b for b in cfgedit.check_runtime(c)[0]))
        for k, v in (("scan_s", 3), ("timeout_s", 2.5), ("sup_s", 0)):
            c = json.loads(json.dumps(cfg)); c[k] = v; self.assertTrue(any(b.startswith(k) for b in cfgedit.check_runtime(c)[0]), k)
        c = json.loads(json.dumps(cfg)); c.setdefault("hmi", {})["sbo_s"] = 0; self.assertTrue(any("hmi.sbo_s" in b for b in cfgedit.check_runtime(c)[0]))

    def test_bus_plan_check_and_auto_fix(self):
        """모선 구성: 모선마다 전압을 세울 전원이 있는지 점검하고, 고칠 수 있으면 고치는 방법을 준다. 모선 전압 계산은 구성을 따른다."""
        from ifps_ems_rt import busplan as bp
        P = {"PV", "DG", "FC", "ESS", "G1", "L1", "L2", "L3"}; R = {"DG": 100, "FC": 100, "PV": 400, "ESS": 500, "G1": 100, "L1": 30, "L2": 40, "L3": 25}
        d = bp.settings(None); self.assertEqual(d, bp.DEFAULT); self.assertEqual(bp.settings({"PV": "B", "X": "A", "DG": "C"})["PV"], "B")
        self.assertEqual(bp.check(d, P, R), []); self.assertEqual(bp.live(d, {"G1", "ESS"}, False), (True, True)); a0 = dict(d); d = dict(d, G1="B")      # 기본 구성: 계통 형성 전원이 모선마다 하나 — 약점 없음, 연계 차단기가 열려도 두 모선이 선다
        i0 = bp.check(d, P, R); self.assertEqual([(i["level"], i["bus"], i["fix"]) for i in i0], [("warn", "A", {"G1": "A"})])                  # 복합전력 ESS 를 모선 B 로 옮겨 놓으면: 모선 A 는 디젤이 돌 때만 전압이 선다(주의) — 되돌리면 풀린다
        a, done = bp.auto(d, P, R); self.assertEqual(a, a0); self.assertEqual(a["G1"], "A"); self.assertEqual(done, ["복합전력 ESS → 모선 A"]); self.assertEqual(bp.check(a, P, R), [])
        b = dict(d, DG="B"); i1 = bp.check(b, P, R); self.assertEqual(i1[0]["level"], "bad"); self.assertIn("정전", i1[0]["text"])                  # 모선 A 에 1등급 부하와 연료전지 · 태양광뿐: 정전 위험
        c = dict(d, ESS="A", G1="A", DG="A", FC="A"); t = " ".join(i["text"] for i in bp.check(c, P, R)); self.assertIn("전원이 모두 모선 A", t); self.assertIn("모선 B 에 늘 전압을 세우는 전원", t)
        self.assertEqual(bp.check(c, P, R)[0]["fix"], {"G1": "B"}); one = P - {"G1", "DG"}; self.assertIsNone(bp.check(dict(d, ESS="B"), one, R)[0]["fix"])  # 계통 형성 전원이 하나뿐이면 옮길 수 없다
        U = {"ESS": ["ESS", "ESS2"]}; two = dict(a0, G1="B")                                       # 추가 장비(2호기)는 호기마다 모선을 따로 정할 수 있다: 이동형 ESS 2대가 모선 B, 복합전력 ESS 도 B → 모선 A 가 약하다
        self.assertEqual(bp.bus_of(two, "ESS2"), "B"); i2 = bp.check(two, P, R, U); self.assertEqual(i2[0]["fix"], {"G1": "A"}); self.assertEqual(bp.check(dict(two, ESS2="A"), P, R, U), [])      # 2호기만 모선 A 로 옮겨도 풀린다
        self.assertEqual(bp.auto(dict(a0, G1="B", ESS="B"), P - {"G1"}, R, U)[1], ["이동형 ESS 2호기 → 모선 A"]); self.assertEqual(bp.settings({"ESS2": "A", "ESS9x": "A", "L9": "B"}).get("ESS2"), "A"); self.assertNotIn("ESS9x", bp.settings({"ESS9x": "A"}))
        self.assertEqual(bp.live(dict(a0, G1="B", ESS2="A"), {"ESS2"}, False), (True, False)); self.assertEqual(bp.unit_name("ESS2"), "이동형 ESS 2호기")
        kw = {"A": {}, "B": {1: 30.0, 2: 40.0}}; lone = bp.check(dict(a0, ESS="A"), P, R, None, kw)             # 부하 하나하나의 모선으로 볼 때: 1 · 2등급이 모선 B 에만 있고 전원은 모두 A
        self.assertTrue(any("전원이 모두 모선 A" in i["text"] for i in lone)); self.assertTrue(any(i["level"] == "bad" and i["bus"] == "B" for i in lone)); self.assertEqual(bp.check(a0, P, R, None, {"A": {1: 30.0}, "B": {3: 20.0}}), [])
        over = bp.check(dict(a, L2="A", L3="A"), P, dict(R, L2=900)); self.assertTrue(any("부하 정격" in i["text"] for i in over))
        self.assertEqual(bp.live(d, {"ESS"}, True), (True, True)); self.assertEqual(bp.live(d, {"ESS"}, False), (False, True)); self.assertEqual(bp.live(a, {"G1", "ESS"}, False), (True, True)); self.assertEqual(bp.live(d, set(), True), (False, False))

    def test_hybrid_alarms(self):
        """복합전력 PCS 경보: 지령한 모드와 PCS 모드가 30초 넘게 다르면, ESS 충전율이 낮으면, 모르는 모드 값이면 알린다. 없는 장치의 경보는 꺼진다."""
        from ifps_ems_rt import hybrid
        class F:
            slots = {"DG": ["DG", "DG2"]}; live = staticmethod(lambda k: ["DG"]); v = {"ess_soc": 60.0, "pcs_mode": 3.0}
            def unit(self, n, suf, val): return self.v[suf]
        class L: by_tag = {"DG.mode_set": 1}
        class RT: cfg = {}; fleet = F(); val = {}; links = {"DG": L}; dev = {}; _w = {"DG.mode_set": 3.0}; posture = "평시"
        rt = RT(); A = lambda now: {k: on for k, on, *_ in hybrid.alarms(rt, now)}
        a = A(0.0); self.assertEqual((a["hy.mode.DG"], a["hy.soc.DG"], a["hy.unknown.DG"], a["hy.mode.DG2"], a["hy.soc.DG2"]), (False, False, False, False, False))
        rt._w["DG.mode_set"] = 2.0; self.assertFalse(A(10.0)["hy.mode.DG"]); self.assertFalse(A(35.0)["hy.mode.DG"]); self.assertTrue(A(41.0)["hy.mode.DG"])      # 다르기 시작한 뒤 30초
        F.v["pcs_mode"] = 2.0; self.assertFalse(A(50.0)["hy.mode.DG"]); F.v["pcs_mode"] = 3.0; self.assertFalse(A(60.0)["hy.mode.DG"])                      # 같아지면 꺼지고, 다시 달라지면 처음부터 잰다
        F.v["ess_soc"] = 12.0; t = {k: txt for k, on, _, _, txt in hybrid.alarms(rt, 70.0) if on}; self.assertIn("발전기로 충전 중", t["hy.soc.DG"])
        rt.posture = "저소음"; t = {k: txt for k, on, _, _, txt in hybrid.alarms(rt, 71.0) if on}; self.assertIn("저소음 태세", t["hy.soc.DG"])
        F.v["pcs_mode"] = 9.0; self.assertTrue(A(72.0)["hy.unknown.DG"]); rt.cfg = {"hybrid": {"modes": {"ess": 9}}}; self.assertFalse(A(73.0)["hy.unknown.DG"])   # 설정에서 값을 맞추면 사라진다

    def test_hybrid_pcs_modes(self):
        """복합전력 PCS 의 운전 모드 선택: 디젤이 필요하면 발전기 + ESS 충전(가득이면 발전기 단독), 필요 없으면 ESS 방전. 복합전력 ESS 가 낮으면 발전기로 충전(이력)."""
        from ifps_ems_rt import hybrid
        c = hybrid.settings(None); self.assertEqual((hybrid.mode_for(True, 60.0, c), hybrid.mode_for(True, 95.0, c), hybrid.mode_for(True, None, c), hybrid.mode_for(False, 60.0, c)), ("charge", "gen", "charge", "ess"))
        bad = []; hybrid.check({"soc_low": 60, "soc_ok": 50, "soc_full": 90}, bad); self.assertTrue(bad); bad = []; hybrid.check({"soc_low": 20, "soc_ok": 50, "soc_full": 90}, bad); hybrid.check(None, bad); self.assertEqual(bad, [])
        for wrong in ({"modes": {"gen": 2}}, {"modes": {"idle": 9}}, {"labels": {"ess": ""}}, {"modes": {"ess": "x"}}):                       # 모드 값이 겹치거나, 모르는 열쇠, 빈 이름, 숫자가 아닌 값
            bad = []; hybrid.check(wrong, bad); self.assertTrue(bad, wrong)
        c2 = hybrid.settings({"soc_low": 30, "modes": {"ess": 30, "charge": 20}, "labels": {"ess": "배터리 운전"}}); self.assertEqual((c2["soc_low"], c2["code"], c2["label"]["ess"], c2["label"]["gen"]), (30.0, {"stop": 0, "gen": 1, "charge": 20, "ess": 30}, "배터리 운전", "발전기 단독"))
        class F:                                              # 실행기 흉내: 복합전력 PCS 두 대
            live = staticmethod(lambda k: ["DG", "DG2"]); soc = {"DG": 60.0, "DG2": 60.0}
            def unit(self, n, suf, val): return self.soc[n]
        class L: by_tag = {"DG.mode_set": 1, "DG2.mode_set": 1}
        class RT:
            cfg = {}; fleet = F(); val = {}; links = {"DG": L, "DG2": L}; dev = {}; wrote = []; notes = []
            def _write1(self, n, tag, v, tol): self.wrote.append((tag, v)); return True
            def note(self, kind, text, actor=""): self.notes.append(text)
        rt = RT(); w = {"DG": False}; hybrid.need(rt, w); self.assertEqual((w["DG"], rt.hy_charge), (False, False))
        self.assertEqual(hybrid.apply(rt, w), [("DG", "ess"), ("DG2", "ess")]); self.assertEqual(rt.wrote[-1], ("DG2.mode_set", 3.0)); self.assertEqual(hybrid.apply(rt, w), [])                 # 같은 모드는 다시 알리지 않는다
        F.soc["DG2"] = 15.0; w = {"DG": False}; hybrid.need(rt, w); self.assertEqual((w["DG"], w.get("_hybrid")), (True, True)); self.assertEqual(hybrid.apply(rt, w), [("DG", "charge"), ("DG2", "charge")])   # 한 대라도 낮으면 발전기로 충전
        F.soc["DG2"] = 40.0; w = {"DG": False}; hybrid.need(rt, w); self.assertTrue(w["DG"])                                       # soc_ok 를 넘을 때까지 이어 간다
        F.soc["DG2"] = 55.0; w = {"DG": False}; hybrid.need(rt, w); self.assertFalse(w["DG"])
        F.soc["DG2"] = 15.0; w = {"DG": False, "_quiet": True}; hybrid.need(rt, w); self.assertFalse(w["DG"])                      # 저소음 태세에서는 켜지 않는다
        F.soc["DG"] = 95.0; self.assertEqual(dict(hybrid.apply(rt, {"DG": True}))["DG"], "gen")                                    # 가득 찬 장치는 발전기 단독
        rt.cfg = {"hybrid": {"modes": {"gen": 11, "charge": 12, "ess": 13, "stop": 10}}}; rt.hy_last = {}; hybrid.apply(rt, {"DG": False}); self.assertEqual(rt.wrote[-1], ("DG2.mode_set", 13.0))   # 설정에서 바꾼 모드 값으로 내린다

    def test_merge_sum_any_mean_and_empty_slot(self):
        f = fleet.Fleet(["DG", "DG2", "ESS", "ESS2", "MTR"]); val = {}; seen = []; mark = lambda tag, ok: seen.append((tag, ok)); st = {"DG": "정상", "DG2": "정상", "ESS": "정상", "ESS2": "정상"}
        self.assertEqual((f.live("DG"), f.n("DG"), f.live("MTR")), (["DG"], 1, ["MTR"]))                                             # 아직 읽기 전: 한 대로 본다
        f.merge({"DG": {"DG.kw": 90.0, "DG.status": 1.0}, "DG2": None, "ESS": {"ESS.kw": -20.0, "ESS.soc": 60.0, "ESS.status": 1.0}, "ESS2": {"ESS2.kw": -10.0, "ESS2.soc": 40.0, "ESS2.status": 0.0}}, st, val, mark)
        self.assertEqual((f.live("DG"), f.live("ESS"), f.empty("DG2"), f.empty("ESS2")), (["DG"], ["ESS", "ESS2"], True, False))
        self.assertEqual((val["DG.kw"], val["ESS.kw"], val["ESS.soc"], val["ESS.status"]), (90.0, -30.0, 50.0, 1.0)); self.assertIn(("ESS.soc", True), seen)
        self.assertEqual((f.running("ESS", val), f.running("DG", val), f.share("ESS"), f.share("DG"), f.share("MTR")), (1, 1, 2, 1, 1))                 # 운전 중인 대수와 설정값을 나눌 대수
        del seen[:]; f.merge({"ESS": {"ESS.kw": -5.0, "ESS.status": 1.0}, "ESS2": {"ESS2.kw": -5.0, "ESS2.soc": 41.0, "ESS2.status": 1.0}}, st, val, mark, bad={"ESS.soc"})
        self.assertEqual((val["ESS.soc"], val["ESS.kw"]), (50.0, -10.0)); self.assertIn(("ESS.soc", False), seen)                                       # 검사에서 떨어진 값이 낀 합산은 하지 않는다(직전 값 유지, 품질 불량 표시)
        del seen[:]; f.merge({"ESS": None, "ESS2": {"ESS2.kw": -99.0, "ESS2.soc": 41.0, "ESS2.status": 1.0}}, st, val, mark); self.assertEqual((val["ESS.kw"], seen), (-10.0, []))   # 한 대를 이번에 읽지 못하면 묵은 값으로 합산하지 않는다
        f.merge({"ESS": {"ESS.kw": -20.0, "ESS.soc": 60.0, "ESS.status": 1.0}, "ESS2": {"ESS2.kw": -10.0, "ESS2.soc": 40.0, "ESS2.status": 0.0}}, st, val, mark)
        self.assertEqual((f.unit("ESS", "kw", val), f.unit("ESS2", "soc", val)), (-20.0, 40.0))                                      # 장치별 값은 따로 남는다
        f.merge({"DG": None, "DG2": {"DG2.kw": 45.0, "DG2.status": 1.0}}, dict(st, DG="두절"), val, mark)                      # 첫 장치가 끊기고 둘째만 있어도 종류 값이 나온다
        self.assertEqual((f.live("DG"), val["DG.kw"], f.share("DG")), (["DG2"], 45.0, 2)); v = f.view(dict(st, DG="두절"), {}, val)
        self.assertEqual((v["DG"]["n"], v["DG"]["seen"], v["DG"]["slots"], [u["id"] for u in v["DG"]["units"]], v["ESS"]["on"]), (1, 2, 2, ["DG", "DG2"], True))
        self.assertEqual(set(f.clean({"DG.kw": 1.0, "DG2.kw": 45.0, "ESS.kw": 2.0, "ESS2.kw": 3.0, "LOAD.kw": 9.0})), {"DG.kw", "DG2.kw", "ESS.kw", "ESS2.kw", "LOAD.kw"})                 # 종류 값(DG.kw)은 한 대라도 있으면 남긴다
        f.merge({"DG": None, "DG2": None}, dict(st, DG="두절", DG2="두절"), val, mark); self.assertEqual(set(f.clean({"DG.kw": 1.0, "DG2.kw": 45.0, "ESS.kw": 2.0, "LOAD.kw": 9.0})), {"ESS.kw", "LOAD.kw"})   # 그 종류가 한 대도 없으면 종류 값도 뺀다
        self.assertTrue(f.skip("ESS3", 0.0) is False and not f.skip("DG", 0.0)); g = fleet.Fleet(["PV", "PV2"]); self.assertFalse(g.skip("PV2", 0.0)); self.assertTrue(g.skip("PV2", 5.0)); self.assertFalse(g.skip("PV2", fleet.PROBE_S + 1))


class FleetLiveTest(unittest.TestCase):
    """가상 장치에 같은 종류 장치를 더 놓고 빼면서 인식·합산·지령 분배를 본다."""
    def setUp(self):
        self.td = tempfile.mkdtemp(); shutil.copytree(os.path.join(ROOT, "config"), os.path.join(self.td, "config"), ignore=shutil.ignore_patterns("state*", "backup"))
        self.eng = Engine(os.path.join(self.td, "config", "runtime.json"), sim=True); self.eng.start(); time.sleep(3.0)

    def tearDown(self):
        self.eng.stop(); shutil.rmtree(self.td, ignore_errors=True)

    def _wait(self, test, limit=25.0):
        t0 = time.monotonic()
        while time.monotonic() - t0 < limit:
            if test(): return True
            time.sleep(0.25)
        return False

    def test_unit_count_buttons_add_and_remove(self):
        """설비 제어 화면의 − · ＋: 가상 장치를 놓으면 조작 없이 인식되고, 빼면 두절 경보 없이 빈 자리로 돌아간다."""
        from ifps_ems_rt.hmi import unitctl
        e = self.eng; pv = lambda: e.snapshot()["fleet"]["PV"]; act = lambda: {a["key"] for a in e.snapshot()["alarms"] if a["state"] == "ACT"}
        self.assertTrue(self._wait(lambda: pv()["n"] == 1)); self.assertEqual(pv()["slots"], 5)
        for want in (2, 3):
            r = unitctl.change(e, "PV", 1, "시험"); self.assertTrue(r["ok"]); self.assertEqual(r["unit"], f"PV{want}")
            self.assertTrue(self._wait(lambda: pv()["n"] == want and len(pv()["units"]) == want), f"PV {want}대 인식")
        b = e.busw.view(); self.assertEqual([u["id"] for u in b["units"]], ["PV2", "PV3"]); self.assertTrue(all(u["bus"] == b["assign"]["PV"] and not u["own"] for u in b["units"]))      # 추가 장비는 처음에 1호기의 모선을 따른다
        with e.lock: r0 = e.busw.change({"op": "set", "node": "PV", "bus": "B"}, "시험")                                                          # 첫 장비(1호기)만 바꾼다 → 다른 호기는 지금 모선에 그대로(한 대씩 고른다)
        self.assertEqual({u["id"]: u["bus"] for u in r0["bus"]["sources"] if u["kind"] == "PV"}, {"PV": "B", "PV2": "A", "PV3": "A"}); self.assertIn("1호기", r0["msg"])
        with e.lock: e.busw.change({"op": "set", "node": "PV", "bus": "A"}, "시험"); e.busw.change({"op": "follow", "node": "PV2"}, "시험"); e.busw.change({"op": "follow", "node": "PV3"}, "시험")
        with e.lock: r = e.busw.change({"op": "set", "node": "PV3", "bus": "B"}, "시험")
        self.assertTrue(r["ok"], r); u3 = next(u for u in r["bus"]["units"] if u["id"] == "PV3"); self.assertEqual((u3["bus"], u3["own"], e.plant.bus["PV3"]), ("B", True, "B"))                 # 호기마다 따로 고른다 → 가상 장치의 모선 계산에도 간다
        with e.lock: self.assertFalse(e.busw.change({"op": "set", "node": "PV9", "bus": "B"}, "시험")["ok"]); self.assertTrue(e.busw.change({"op": "follow", "node": "PV3"}, "시험")["ok"]); self.assertNotIn("PV3", e.busw.assign)
        r = unitctl.change(e, "PV", -1, "시험"); self.assertEqual((r["ok"], r["unit"]), (True, "PV3"))
        self.assertTrue(self._wait(lambda: [u["id"] for u in pv()["units"]] == ["PV", "PV2"] and "PV3" not in e.rt.seen), "뺀 장치는 목록에서 사라진다")
        self.assertFalse([k for k in act() if k in ("link.PV3", "absent.PV3")], {"link": {n: (e.rt.lm.state.get(n), e.rt.links[n].err) for n in ("PV", "PV2", "PV3", "DG")}, "scan": (round(e.rt.max_scan_s, 2), e.rt.n_over, e.rt.n_scan), "events": [x["text"][:40] for x in e.rt.events[-14:]]})      # 일부러 뺀 장치는 두절 경보가 아니다(다른 장치의 경보는 여기서 보지 않는다 — 시험 장비가 느리면 흔들린다)
        time.sleep(7.0); self.assertEqual(unitctl.change(e, "PV", 1, "시험")["unit"], "PV3"); self.assertTrue(self._wait(lambda: pv()["n"] == 3)); time.sleep(3.0)      # 뺀 자리에 다시 놓을 수 있다
        self.assertFalse([x["text"] for x in e.rt.events if "PV3 생존 계수 정지" in x["text"]])                                       # 다시 놓을 때 묵은 생존 계수로 '정지' 경보가 뜨지 않는다
        self.assertEqual(e.rt.fleet.span("PV.kw", "MTR"), 4);      # 인식 3대 + 빈 자리가 있을 때의 한 대분 여유(막 연결한 장치가 인식되기 전에 합계가 먼저 커진다)
        self.assertEqual((e.rt.fleet.span("PV.kw", "PV"), e.rt.fleet.span("LOAD.kw", "MTR")), (1, 1))      # 게이트웨이가 재는 합계의 범위는 대수만큼 넓어진다
        for _ in range(2): self.assertTrue(unitctl.change(e, "PV", 1, "시험")["ok"])
        self.assertTrue(self._wait(lambda: pv()["n"] == 5)); self.assertFalse(unitctl.change(e, "PV", 1, "시험")["ok"])                          # 자리가 다 차면 알려 준다
        self.assertRaises(ValueError, unitctl.change, e, "MTR", 1, "시험"); self.assertRaises(ValueError, unitctl.change, e, "PV", 2, "시험")
        for _ in range(4): unitctl.change(e, "PV", -1, "시험")
        self.assertTrue(self._wait(lambda: len(pv()["units"]) == 1))

    def test_archive_follows_unit_changes(self):
        """장치를 놓고 빼도 기록 · 보고가 사실대로 남는다: 있는 장치의 값만 저장하고, 보고서에 장치 구성 표가 들어간다."""
        import io, zipfile
        from ifps_ems_rt import archdev
        from ifps_ems_rt.hmi import report, unitctl
        e = self.eng; rt = e.rt; pv = lambda: e.snapshot()["fleet"]["PV"]
        self.assertTrue(self._wait(lambda: pv()["n"] == 1)); unitctl.change(e, "PV", 1, "시험"); self.assertTrue(self._wait(lambda: pv()["n"] == 2 and "PV2.lim" in rt.val))
        c = rt.fleet.clean(rt.val); self.assertIn("PV2.lim", c); self.assertIn("PV.kw", c); self.assertNotIn("PV3.lim", c)                       # 있는 장치의 값은 남는다
        x = zipfile.ZipFile(io.BytesIO(report.build(e, e.archw.store, {"days": "1"})[1])).read("word/document.xml").decode("utf-8")
        for w in ("1.5 장치 구성", "2 / 5", "PV2 "): self.assertIn(w, x)                                                                          # 보고서: 인식 / 자리, 장치별 상태
        self.assertNotIn(">PV5<", x); self.assertNotIn(">DG4<", x)                                                                              # 빈 자리는 장치 상태 표에 적지 않는다
        self.assertTrue([t for t in rt.events if "PV 2대 인식" in t["text"]]); self.assertTrue([t for t in rt.events if "PV2 가상 장치 놓기" in t["text"]])      # 대수 변화가 기록에 남는다
        unitctl.change(e, "PV", -1, "시험"); self.assertTrue(self._wait(lambda: len(pv()["units"]) == 1 and pv()["n"] == 1))
        self.assertIn("PV2.lim", rt.val); c = rt.fleet.clean(rt.val); self.assertNotIn("PV2.lim", c); self.assertNotIn("PV2.status", c); self.assertIn("PV.kw", c); self.assertIn("LOAD.kw", c)      # 뺀 장치의 묵은 값은 저장하지 않는다
        self.assertTrue([t for t in rt.events if "PV2 빼기" in t["text"]])
        self.assertEqual((archdev._name("DG2"), archdev._name("ESS3"), archdev._name("DG"), archdev._name("FSU2")), ("디젤발전기 2", "ESS 3", "디젤발전기", "FSU2"))      # 장치별 자료의 이름

    def test_vehicle_pairs_and_hybrid_capacity(self):
        """차량 단위 대수: ④ 수소 차량은 연료전지와 수전해가 함께 늘고 줄며, ① 복합전력의 계통 형성 용량은 인식한 디젤 대수를 따른다."""
        from ifps_ems_rt.hmi import unitctl
        e = self.eng; rt = e.rt; fl = lambda: e.snapshot()["fleet"]; ids = lambda k: [u["id"] for u in fl()[k]["units"]]
        self.assertTrue(self._wait(lambda: fl()["FC"]["n"] == 1 and fl()["ELZ"]["n"] == 1)); self.assertEqual((fl()["ELZ"]["slots"], rt.g1_n(), rt.g1_kw()), (4, 1, 100.0))
        r = unitctl.change(e, "FC", 1, "시험"); self.assertEqual(r["unit"], "FC2"); self.assertIn("ELZ2", r["msg"])
        self.assertTrue(self._wait(lambda: ids("FC") == ["FC", "FC2"] and ids("ELZ") == ["ELZ", "ELZ2"]), "연료전지와 수전해가 함께 인식")
        r = unitctl.change(e, "ELZ", -1, "시험"); self.assertEqual(r["unit"], "ELZ2"); self.assertIn("FC2", r["msg"])                              # 어느 쪽 카드에서 눌러도 한 차량이 빠진다
        self.assertTrue(self._wait(lambda: ids("FC") == ["FC"] and ids("ELZ") == ["ELZ"]))
        unitctl.change(e, "DG", 1, "시험"); self.assertTrue(self._wait(lambda: ids("DG") == ["DG", "DG2"]))
        self.assertEqual((rt.g1_n(), rt.g1_kw(), e.kpi()["g1_kw"], e.kpi()["g1_n"]), (2, 200.0, 200.0, 2)); self.assertEqual(rt.online_kw(0, 0).count(100.0), 2)      # 형성 용량이 차량 대수만큼
        unitctl.change(e, "DG", -1, "시험"); self.assertTrue(self._wait(lambda: ids("DG") == ["DG"])); self.assertEqual(rt.g1_kw(), 100.0)

    def test_hybrid_modes_follow_auto_control_live(self):
        """운전 중인 TPCS(가상 장치)에서 자동 제어가 복합전력 PCS 의 모드를 바꾼다: 디젤 필요 → 발전기 + ESS 충전, 가득 → 발전기 단독, 불필요 → ESS 방전, 복합전력 ESS 저충전 → 충전."""
        e = self.eng; rt = e.rt; p = e.plant; mode = lambda: int(round(p.get("DG.pcs_mode")))
        def run(**sets):
            for t, v in sets.items(): e.sim_action({"action": "set", "tag": t.replace("_", ".", 1), "value": v, "hold": True}, "시험")
            time.sleep(2.5)
            with e.lock: rt.t_ctl = -1e9
        self.assertTrue(self._wait(lambda: "DG.pcs_mode" in rt.val and mode() == 3)); self.assertEqual(e.kpi()["hy"]["label"]["ess"], "ESS 방전")       # 처음: ESS 방전(계통 형성)
        run(ESS_soc=18.0); self.assertTrue(self._wait(lambda: p.get("DG.status") > 0.5 and mode() == 2, 45.0), "디젤 필요 → 발전기 + ESS 충전")
        self.assertTrue(self._wait(lambda: p.get("DG.ess_kw") < -1.0)); self.assertTrue([x for x in rt.events if "복합전력 모드 2" in x["text"]])
        e.plant.set("DG.ess_soc", 96.0); run(); self.assertTrue(self._wait(lambda: mode() == 1, 30.0), "복합전력 ESS 가득 → 발전기 단독")
        e.plant.set("DG.ess_soc", 60.0); run(ESS_soc=85.0, PV_kw=260.0); self.assertTrue(self._wait(lambda: p.get("DG.status") < 0.5 and mode() == 3, 60.0), "디젤 불필요 → ESS 방전")
        e.plant.set("DG.ess_soc", 12.0); run(); self.assertTrue(self._wait(lambda: p.get("DG.status") > 0.5 and mode() == 2, 45.0), "복합전력 ESS 저충전 → 발전기로 충전")
        self.assertFalse([a["key"] for a in e.snapshot()["alarms"] if a["state"] == "ACT" and a["key"].startswith("q5.DG")])                             # 새 신호가 범위 밖으로 걸리지 않는다

    def test_extra_units_are_recognized_summed_and_commanded(self):
        e = self.eng; rt = e.rt; fl = lambda: e.snapshot()["fleet"]; act = lambda: {a["key"] for a in e.snapshot()["alarms"] if a["state"] == "ACT"}
        self.assertTrue(self._wait(lambda: fl()["DG"]["n"] == 1 and fl()["ESS"]["n"] == 1)); self.assertFalse([k for k in act() if k.startswith(("link.", "absent."))])      # 빈 자리는 경보가 아니다
        self.assertRaises(ValueError, e.sim_action, {"action": "unit", "target": "MTR", "on": False}, "시험")
        for n in ("DG2", "ESS2", "PV2"): e.sim_action({"action": "unit", "target": n, "on": True}, "시험")
        self.assertTrue(self._wait(lambda: (fl()["DG"]["n"], fl()["ESS"]["n"], fl()["PV"]["n"]) == (2, 2, 2)))                                                # 조작 없이 인식
        self.assertTrue([x for x in rt.events if "DG 2대 인식" in x["text"]]); s = e.snapshot(); self.assertEqual(s["devices"]["DG2"]["absent"], False)
        self.assertTrue(self._wait(lambda: abs(rt.val["ESS.kw"] - rt.fleet.unit("ESS", "kw", rt.val) - rt.fleet.unit("ESS2", "kw", rt.val)) < 0.5 and abs(rt.fleet.unit("ESS", "kw", rt.val) - rt.fleet.unit("ESS2", "kw", rt.val)) < 0.5))
        self.assertEqual(rt.val.get("CB.ESS2"), 1); e.sim_action({"action": "cb", "target": "ESS2", "on": False}, "시험")                                    # 장비 한 대마다 차단기: 2호기 차단기만 열면 그 한 대만 떨어지고 1호기가 다 맡는다
        self.assertTrue(self._wait(lambda: rt.val.get("CB.ESS2") == 0 and abs(rt.fleet.unit("ESS2", "kw", rt.val)) < 0.05 and abs(rt.val["ESS.kw"] - rt.fleet.unit("ESS", "kw", rt.val)) < 0.5 and rt.val.get("CB.ESS") == 1))
        e.sim_action({"action": "fault", "target": "PV2", "code": 51}, "시험"); self.assertTrue(self._wait(lambda: rt.val.get("CB.PV2") == 2 and rt.val.get("FLT.PV2") == 51 and rt.val.get("CB.PV") == 1))
        self.assertRaises(ValueError, e.sim_action, {"action": "cb", "target": "ESS9", "on": False}, "시험")
        self.assertTrue(rt._fed("ESS", 1)); e.sim_action({"action": "cb", "target": "ESS", "on": False}, "시험")                                          # TPCS 판단: 차단기가 닫힌 ESS 가 하나라도 있어야 공급 능력에 넣는다
        self.assertTrue(self._wait(lambda: rt.val.get("CB.ESS") == 0 and not rt._fed("ESS", 1))); e.sim_action({"action": "cb", "target": "ESS", "on": True}, "시험"); self.assertTrue(self._wait(lambda: rt._fed("ESS", 1)))
        self.assertEqual(rt.val.get("CB.G1_2"), 1); self.assertEqual(rt._g1_avail(), 200.0); e.sim_action({"action": "cb", "target": "G1_2", "on": False}, "시험")       # 복합전력 차량마다 ESS 차단기: 2호 차량 것만 열면 한 대분만 남는다
        self.assertTrue(self._wait(lambda: rt._g1_avail() == 100.0 and any(a["key"] == "cb.open.G1_2" and a["state"] == "ACT" for a in e.snapshot()["alarms"])))
        e.sim_action({"action": "cb", "target": "G1_2", "on": True}, "시험"); self.assertTrue(self._wait(lambda: rt._g1_avail() == 200.0))
        self.assertEqual({u["id"]: "ess_kw" in u for u in fl()["DG"]["units"]}, {"DG": True, "DG2": True})
        with e.lock: r = e.busw.change({"op": "set", "node": "G1_2", "bus": "B"}, "시험")                                                                    # 복합전력 ESS 도 차량마다 모선을 고른다
        self.assertTrue(r["ok"], r); self.assertEqual({u["id"]: u["bus"] for u in r["bus"]["sources"] if u["kind"] == "G1"}, {"G1": "A", "G1_2": "B"}); self.assertIn("복합전력 ESS 2호기", r["msg"])
        with e.lock: self.assertFalse(e.busw.change({"op": "set", "node": "G1_9", "bus": "B"}, "시험")["ok"]); e.busw.change({"op": "reset"}, "시험")
        for n in ("ESS2", "PV2"): e.sim_action({"action": "cb", "target": n, "on": True}, "시험")
        self.assertTrue(self._wait(lambda: rt.val.get("CB.ESS2") == 1 and rt.val.get("CB.PV2") == 1 and abs(rt.fleet.unit("ESS", "kw", rt.val) - rt.fleet.unit("ESS2", "kw", rt.val)) < 0.5))
        with e.lock: rt.t_ctl = -1e9; e.sim_action({"action": "set", "tag": "ESS.soc", "value": 22.0, "hold": False}, "시험"); e.plant.set("ESS2.soc", 22.0)
        self.assertTrue(self._wait(lambda: e.plant.get("DG.status") > 0.5 and e.plant.get("DG2.status") > 0.5, 40.0), "두 대 모두 기동")                          # 기동 지령은 있는 장치 모두에게
        self.assertTrue(self._wait(lambda: abs(rt.val.get("DG.kw", 0) - 180.0) < 1.0)); self.assertEqual(e.kpi()["online_kw"].count(rt.site.dg_kw), 2)             # 합산과 용량
        from ifps_ems_rt.hmi import fuelwatch
        self.assertTrue(self._wait(lambda: rt.val.get("DG.fuel_l", 0) > 1700)); d = fuelwatch.status(e)[0]; self.assertTrue(85 < d[2] <= 90 and "2대" in d[1], d)   # 연료 %는 탱크 두 개 기준
        e.plant.set("DG2.mode", 1); self.assertTrue(self._wait(lambda: rt.dev["DG2"].manual)); self.assertEqual((rt._ready("DG"), rt.fleet.running("DG", rt.val)), (1, 2)); e.plant.set("DG2.mode", 0)   # 현장 수동인 장치는 새로 기동할 대수에서 뺀다
        with e.lock: self.assertTrue(rt._write("ESS", "ESS.kw_set", 80.0, 0.0))
        self.assertTrue(self._wait(lambda: abs(e.plant.get("ESS.kw_set") - 40.0) < 0.6 and abs(e.plant.get("ESS2.kw_set") - 40.0) < 0.6))                    # 설정값은 똑같이 나눈다
        e.sim_action({"action": "unit", "target": "DG2", "on": False}, "시험")                                                                                 # 쓰던 장치가 끊기면 평소대로 1등급 두절
        self.assertTrue(self._wait(lambda: "link.DG2" in act() and fl()["DG"]["n"] == 1)); self.assertTrue(self._wait(lambda: abs(rt.val.get("DG.kw", 0) - 90.0) < 1.0))
        e.sim_action({"action": "unit", "target": "ESS2", "on": False}, "시험"); self.assertTrue(self._wait(lambda: fl()["ESS"]["n"] == 1))
        with e.lock: rt._write("ESS", "ESS.kw_set", 60.0, 0.0)
        self.assertTrue(self._wait(lambda: abs(e.plant.get("ESS.kw_set") - 30.0) < 0.6))                                                                    # 끊긴 장치의 몫을 남은 장치에 몰아 주지 않는다
        r = e.select("DG", "stop", "시험"); self.assertTrue(r["ok"], r)                                                                                    # 한 대라도 받을 수 있으면 손 지령 가능

    def test_kind_not_brought_is_marked_absent_and_replaced(self):
        td = tempfile.mkdtemp(); shutil.copytree(os.path.join(ROOT, "config"), os.path.join(td, "config"), ignore=shutil.ignore_patterns("state*", "backup"))
        e = Engine(os.path.join(td, "config", "runtime.json"), sim=True); e.plant.gone.add("DG")                                                           # 디젤을 가져오지 않은 작전지
        try:
            e.start(); act = lambda: {a["key"]: a["prio"] for a in e.snapshot()["alarms"] if a["state"] == "ACT"}
            self.assertTrue(self._wait(lambda: e.snapshot()["devices"]["DG"]["absent"] and "absent.DG" in act())); a = act(); self.assertEqual(a["absent.DG"], 3); self.assertNotIn("link.DG", a)
            self.assertEqual((e.snapshot()["fleet"]["DG"]["n"], e.snapshot()["fleet"]["DG"]["seen"]), (0, 0))
            with e.lock: e.rt.val["ESS.soc"] = 20.0; w = e.rt.decide()
            self.assertEqual((w["DG"], w["FC"], w.get("_swap")), (False, True, "DG"))                                                                     # 없는 디젤 대신 연료전지
        finally:
            e.stop(); shutil.rmtree(td, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
