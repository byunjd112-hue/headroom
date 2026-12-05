# -*- coding: utf-8 -*-
"""AI 운용 보조(TPCS 도우미): 지금 상태를 읽어 ① 근본 원인을 묶고 ② 앞으로 몇 시간을 내다보고 ③ 할 일을 순서대로 권하며 ④ 운용자의 질문에 답한다.

설계 원칙
  - 폐쇄망 전용: 외부 서버나 인터넷을 쓰지 않는다. 판단 재료는 TPCS 안의 것뿐이다(계측값, 경보, 무정전 점검, 예측, 조치 안내, 사용자 설명서).
  - 권고만 한다: 장비를 직접 움직이지 않는다. 지령이 필요하면 '제안'으로 내놓고, 운용자가 화면의 선택-실행(SBO)으로 보낸다. 연동 · 인터록 점검은 그대로 거친다.
  - 근거를 댄다: 권고마다 어떤 값 때문인지(근거)와 어디서 왔는지(조치 안내 · 설명서 · 예측)를 붙인다. 추정이면 '추정'이라고 쓴다.
이 파일은 계산만 한다(통신 · 화면 없음). 상황(ctx)은 hmi/agentwatch.py 가 엔진에서 모아 넘긴다. 시험은 tests/test_agent.py.
"""
import math, re

LEVEL = {"urgent": 0, "warn": 1, "info": 2}
LEVEL_KO = {"urgent": "긴급", "warn": "주의", "info": "참고"}


def _f(id_, level, title, why, do=(), **kw):
    """권고 한 건. why: 근거(값이 든 글), do: 할 일(순서대로). kw — ref: 조치 안내 항목, go: 볼 화면, cmd: 제안 지령 {dev, cmd, label}, conf: 확실 | 추정."""
    return {"id": id_, "level": level, "title": title, "why": list(why), "do": list(do), "ref": kw.get("ref", ""), "go": kw.get("go", ""), "cmd": kw.get("cmd"), "conf": kw.get("conf", "확실")}


# ───────────────────────────────── ① 근본 원인 묶기
def _related(alarms, dev):
    """그 장치에서 나온 경보(장치 이름이 출처이거나 글에 든 것) — 통신 두절에서 번진 경보를 한 원인으로 묶는다."""
    pat = re.compile(r"(?<![A-Z0-9])" + re.escape(dev) + r"(?![0-9])")
    return [a for a in alarms if a.get("state") == "ACT" and not a["key"].startswith(("link.", "evt.")) and (a.get("src") == dev or pat.search(a.get("text", "")))]


def comm_roots(ctx):
    """통신이 끊긴 장치마다 한 건: 번진 경보 수를 세어 '이것부터 고치면 나머지가 따라 풀린다'를 알린다."""
    out = []; alarms = ctx.get("alarms", [])
    for dev, st in sorted(ctx.get("links", {}).items()):
        if st not in ("두절", "경로 저하") or dev in ctx.get("absent", ()): continue
        rel = _related(alarms, dev); lost = st == "두절"
        why = [f"{dev} 통신 상태: {st}"] + ([f"이 장치에서 번진 경보 {len(rel)}건: " + ", ".join(a["text"][:28] for a in rel[:3]) + (" …" if len(rel) > 3 else "")] if rel else [])
        if lost and dev in ctx.get("forming", ()): why.append(f"{dev} 는 모선 전압을 세우는 전원이다 — 지령이 막혀 자동 제어가 이 장치를 쓰지 못한다")
        out.append(_f(f"comm.{dev}", "urgent" if lost and dev in ctx.get("forming", ()) else "warn", f"{dev} 통신 {'두절' if lost else '경로 저하'}이 근본 원인", why,
                      ["통신 진단 화면에서 경로 A · B 상태와 마지막 응답 시각을 본다", "장치 제어기의 통신 표시등과 랜선 · 스위치 포트를 본다", "통신이 돌아오면 번진 경보는 함께 복귀한다"],
                      ref="link" if lost else "deg", go="comm"))
    return out


def chattering(ctx):
    """같은 경보가 짧은 시간에 여러 번 발생 · 복귀를 되풀이하면 문턱값 근처에서 흔들리는 것이다(센서 · 접점 · 설정값 점검)."""
    out = []; win = float(ctx.get("chatter_min", 30)) * 60; now = ctx.get("now", 0.0); cnt = {}
    for j in ctx.get("journal", []):
        if j.get("ev") in ("발생", "재발생") and now - j.get("t", 0) <= win: cnt[j["text"][:60]] = cnt.get(j["text"][:60], 0) + 1
    for text, n in sorted(cnt.items(), key=lambda x: -x[1]):
        if n >= int(ctx.get("chatter_n", 4)):
            out.append(_f("chat." + str(abs(hash(text)) % 10 ** 8), "warn", "같은 경보가 되풀이됨(문턱값 근처에서 흔들림)", [f"'{text}' 가 최근 {win / 60:.0f}분에 {n}번 발생"],
                          ["그 값의 추세를 보고 문턱값 근처를 오르내리는지 확인한다", "센서 접속과 신호선 차폐를 점검한다", "흔들림이 정상 운전 범위라면 설정값의 여유(히스테리시스)를 엔지니어에게 요청한다"], go="trends", conf="추정"))
            if len(out) >= 2: break
    return out


# ───────────────────────────── ② 앞으로 몇 시간 내다보기(예측 기반)
def ess_outlook(ctx):
    """ESS 가 하한(soc_min)에 닿기까지 남은 시간을 예측으로 센다. 부하는 예측 구간의 위쪽, 태양광은 아래쪽(보수적으로)을 쓴다.
    반환: {"h": 남은 시간 또는 None(지평 안에 닿지 않음), "kwh": 쓸 수 있는 에너지, "basis": 근거 글} 또는 None(자료 없음)."""
    k = ctx.get("kpi") or {}; fc = ctx.get("forecast") or {}; soc = k.get("soc")
    if soc is None or not ctx.get("ess_kwh") or not fc.get("ok") or not fc.get("load_hi"): return None
    kwh = max(0.0, (soc - k.get("soc_lo", 20.0)) / 100.0 * ctx["ess_kwh"]); other = max(k.get("dg", 0.0), 0.0) + max(k.get("fc", 0.0), 0.0) + max(k.get("grid", 0.0), 0.0) + max(k.get("gdg", 0.0), 0.0)
    left = kwh; hz = int(float(ctx.get("horizon_h", 6)) * 4); lo = fc.get("pv_lo") or fc.get("pv") or []
    for i in range(min(hz, len(fc["load_hi"]))):
        if i < 2: net = k.get("load", 0.0) - k.get("pv", 0.0) - other                 # 첫 30분은 지금 잰 값 그대로(예측보다 지금이 정확하다)
        else: net = fc["load_hi"][i] - (lo[i] if i < len(lo) else 0.0) - other        # 그 뒤는 예측: ESS 가 메워야 할 몫(kW)
        if net <= 0: continue
        if left - net * 0.25 <= 0: return {"h": (i + left / net * 4) / 4.0, "kwh": kwh, "basis": "첫 30분은 지금 값, 그 뒤는 부하 예측 위쪽과 태양광 예측 아래쪽, 발전기 출력은 지금 그대로"}
        left -= net * 0.25
    return {"h": None, "kwh": kwh, "basis": f"{hz / 4:g}시간 안에는 하한에 닿지 않음"}


def energy_plan(ctx):
    """예측으로 본 ESS 고갈 시각에 맞춰 발전기를 미리 준비하도록 권한다. 자동 제어가 켜져 있으면 TPCS 가 할 일을 알려 주는 참고로 낮춘다."""
    o = ess_outlook(ctx); k = ctx.get("kpi") or {}
    if o is None or o["h"] is None or ctx.get("mode") == "grid": return []
    h = o["h"]; why = [f"ESS 충전율 {k.get('soc', 0):.0f}% → 하한 {k.get('soc_lo', 20):.0f}% 까지 쓸 수 있는 에너지 약 {o['kwh']:.0f} kWh", f"예측상 약 {h:.1f}시간 뒤 하한 도달({o['basis']})"]
    dg_off = k.get("dg_run", 0) == 0; auto = ctx.get("auto", True)
    if h > float(ctx.get("plan_h", 3)) or not dg_off: return []
    if auto:
        return [_f("plan.ess", "info", f"약 {h:.1f}시간 뒤 ESS 하한 — 자동 제어가 디젤발전기를 기동할 예정", why + ["자동 제어가 켜져 있어 충전율 문턱값에서 TPCS 가 기동한다"],
                   ["디젤 연료 잔량과 발전기 주변 안전을 미리 확인한다", "현장 수동 모드로 두지 않는다(수동이면 자동 기동이 막힌다)"], ref="soc_lo", go="energy", conf="추정")]
    return [_f("plan.ess", "urgent" if h < 1.0 else "warn", f"약 {h:.1f}시간 뒤 ESS 하한 — 디젤발전기 기동을 권함", why + ["자동 제어가 꺼져 있어 TPCS 가 스스로 기동하지 않는다"],
               ["연료 잔량과 발전기 주변 안전을 확인한다", "아래 [제안 지령]으로 디젤발전기를 기동하거나 자동 제어를 켠다"], ref="soc_lo", go="control",
               cmd={"dev": "DG", "cmd": "start", "label": "디젤발전기 기동"}, conf="추정")]


def reserve(ctx):
    """N-1 순동 예비력이 모자라면(전원 한 대가 빠지면 1 · 2등급을 감당 못 함) 연료전지를 병렬로 올리도록 권한다."""
    k = ctx.get("kpi") or {}; m = k.get("reserve_margin")
    if m is None or m >= 0 or ctx.get("mode") == "grid": return []
    fc_ok = (k.get("h2_h") or 0) > 1.0; why = [f"전원 한 대가 빠지면 1 · 2등급 부하를 감당할 용량이 {-m:.0f} kW 모자람", f"수소로 연료전지를 정격 운전할 수 있는 시간 약 {k.get('h2_h') or 0:.1f}시간"]
    if ctx.get("auto", True): return [_f("reserve", "info", "예비력 부족 — 자동 제어가 연료전지를 병렬로 올리는 중", why, ["연료전지 운전 상태를 설비 제어 화면에서 확인한다"], ref="reserve", go="control")]
    return [_f("reserve", "warn", "예비력 부족 — 연료전지 병렬 운전을 권함", why, ["수소 잔량을 확인한다", "아래 [제안 지령]으로 연료전지를 기동한다" if fc_ok else "수소가 모자라면 3등급 부하 절감을 검토한다"],
               ref="reserve", go="control", cmd={"dev": "FC", "cmd": "start", "label": "연료전지 기동"} if fc_ok else None)]


def supplies(ctx):
    """연료 · 수소가 정격 운전 기준 경고 시간보다 적게 남았으면 보충 요청 시각을 계산해 알린다."""
    out = []; warn_h = float(ctx.get("fuel_warn_h", 8)); lead = float(ctx.get("supply_lead_h", 4))
    for dev, name, pct, lit, hrs in ctx.get("fuel", []):
        if hrs is None or hrs >= warn_h + lead: continue
        out.append(_f(f"fuel.{dev}", "urgent" if hrs < 2 else "warn", f"{name} 연료 보충 요청 시점", [f"잔량 {pct:.0f}% ({lit:.0f} L), 정격 연속 운전 기준 약 {hrs:.1f}시간", f"보급에 {lead:g}시간이 걸린다고 보면 지금 요청해야 끊기지 않음"],
                      ["상급자에게 보고하고 연료 보충을 요청한다", "보충 전까지 디젤 대신 연료전지 · 태양광을 먼저 쓰도록 3등급 부하 절감을 검토한다"], ref="fuel", go="overview"))
    k = ctx.get("kpi") or {}; h2h = k.get("h2_h")
    if h2h is not None and h2h < warn_h and k.get("fc", 0) > 0:
        out.append(_f("h2", "warn", "수소 보충 요청 시점", [f"수소 {k.get('h2', 0):.0f} Nm³, 연료전지 정격 운전 기준 약 {h2h:.1f}시간"], ["수소 보충을 요청한다", "수소 차량 이격 거리와 환기를 지킨다"], ref="h2", go="overview"))
    return out


# ───────────────────────────── ③ 구성 · 운용 상태
def structure(ctx):
    """무정전 점검(N-1)의 '정전으로 이어질 약점'과 고치는 방법을 그대로 옮긴다(같은 계산을 다시 하지 않는다)."""
    out = []
    for i, x in enumerate([x for x in (ctx.get("n1") or {}).get("items", []) if x["level"] == "bad"][:3]):
        out.append(_f(f"n1.{i}.{x['area']}", "warn", f"무정전 약점({x['area']})", [x["text"]], [x["fix"]] if x.get("fix") else ["환망 화면의 무정전 점검 표를 연다"], ref="n1_weak", go="ring"))
    return out


def operations(ctx):
    """운용 상태: 현장 수동 모드로 남은 장치, 오래 꺼진 자동 제어, 자동 부하 차단, 미확인 경보가 쌓임."""
    out = []; man = [n for n, v in sorted(ctx.get("manual", {}).items()) if v]
    if man: out.append(_f("manual", "info", "현장 수동 모드로 남은 장치", [", ".join(man) + " — TPCS 지령이 막혀 있다"], ["현장 작업이 끝났으면 장치를 원격(자동)으로 되돌린다"], ref="man", go="control"))
    if not ctx.get("auto", True) and ctx.get("auto_off_min", 0) >= 10:
        out.append(_f("auto", "warn", "자동 제어가 오래 꺼져 있음", [f"자동 제어 해제 {ctx['auto_off_min']:.0f}분째 — 충전율 · 예비력 · 부하 차단을 사람이 맡고 있다"], ["필요한 수동 작업이 끝났으면 자동 제어를 켠다"], ref="auto_off", go="control"))
    if ctx.get("shed"): out.append(_f("shed", "warn", "부하 자동 차단 · 절감 중", ["급전선 " + ", ".join(ctx["shed"]) + " 이(가) 공급 부족으로 줄었다"],
                                    ["전원(발전기 · 연료전지)을 더 올리면 TPCS 가 단계를 거꾸로 밟아 되살린다", "부하 관리 화면에서 단계를 본다"], ref="shed", go="loads"))
    un = ctx.get("unack", 0)
    if un >= int(ctx.get("unack_n", 10)): out.append(_f("unack", "info", f"확인하지 않은 경보 {un}건", ["경보가 쌓이면 새 경보를 놓치기 쉽다"], ["경보 화면에서 내용을 읽고 처리한 것부터 확인한다(전체 확인은 읽은 뒤에)"], go="alarms"))
    return out


def _guide(ctx, key):
    """경보 열쇠의 앞머리로 조치 안내 항목을 찾는다(가장 길게 맞는 것). 반환: 항목 또는 None."""
    best = None
    for g in ctx.get("guides", []):
        m = max((len(x) for x in g["match"] if key.startswith(x)), default=0)
        if m and (best is None or m > best[0]): best = (m, g)
    return best[1] if best else None


def alarm_guides(ctx):
    """긴급 · 중요 경보(1 · 2등급) 가운데 다른 권고(통신 두절 원인 등)로 설명되지 않는 것마다 조치 안내의 점검 순서를 붙여 권한다."""
    out = []; lost = {d for d, st in ctx.get("links", {}).items() if st == "두절"}; covered = {"bus.plan", "n1.weak", "reserve", "fuel", "h2.lo", "auto.off"}
    for a in ctx.get("alarms", []):
        if a.get("state") != "ACT" or a.get("prio", 4) > 2 or a["key"].startswith(("evt.", "link.", "deg.")) or a["key"] in covered or a["key"].startswith(("fuel.", "man.")): continue
        if a.get("src") in lost or any(_related([a], d) for d in lost): continue                  # 통신 두절에서 번진 것은 원인 권고 한 건으로 충분하다
        g = _guide(ctx, a["key"])
        out.append(_f(f"alarm.{a['key']}", "urgent" if a["prio"] == 1 else "warn", (a["text"] if a["text"].startswith(a.get("src") or "\0") else f"{a.get('src', '')} {a['text']}")[:48], [f"{a['prio']}등급 경보 발생 중" + ("" if a.get("acked") else "(확인 전)")] + ([g["meaning"]] if g and g.get("meaning") else []),
                      (g or {}).get("steps", [])[:4] or ["경보 화면에서 내용과 장치를 확인한다"], ref=g["id"] if g else "", go="alarms"))
    return out[:6]


RULES = (comm_roots, alarm_guides, energy_plan, reserve, supplies, structure, operations, chattering)


def diagnose(ctx):
    """모든 규칙을 돌려 권고를 급한 순서로 낸다. 한 규칙이 실패해도 나머지는 돈다(실패는 참고 한 건으로 남긴다)."""
    out = []
    for r in RULES:
        try: out += r(ctx)
        except (KeyError, TypeError, ValueError, ZeroDivisionError) as e:
            out.append(_f(f"err.{r.__name__}", "info", "판단 규칙 하나를 건너뜀", [f"{r.__name__}: {type(e).__name__}"], conf="추정"))
    out.sort(key=lambda x: (LEVEL[x["level"]], x["id"])); return out


def summary(ctx, items):
    """한 줄 상황 요약(화면 머리 · 질의 응답의 첫 줄)."""
    k = ctx.get("kpi") or {}; o = ess_outlook(ctx); mode = {"grid": "주둔지 · 상전 연계", "island": "자립 운전"}.get(ctx.get("mode"), str(ctx.get("mode") or ""))
    s = f"{mode}. 부하 {k.get('load', 0):.0f} kW, 태양광 {k.get('pv', 0):.0f} kW, ESS 충전율 {k.get('soc', 0):.0f}%"
    if o and o.get("h") is not None: s += f", 예측상 {o['h']:.1f}시간 뒤 ESS 하한"
    n = {lv: sum(1 for x in items if x["level"] == lv) for lv in LEVEL}
    return s + (". 권고 " + ", ".join(f"{LEVEL_KO[lv]} {n[lv]}" for lv in LEVEL if n[lv]) if items else ". 지금 할 일 없음")


# ───────────────────────────── ④ 질의 응답(설명서 · 조치 안내에서 찾기)
STOP = {"까지", "에서", "하는", "있는", "언제", "어때", "지금", "무엇", "어떻", "떻게", "게해", "해야", "하나", "는지", "인가", "했어", "됐어", "떴어", "버텨", "해요", "나요", "습니", "니다", "으로", "에는", "하고"}


def _toks(s, stop=False):
    """한글은 두 글자씩, 영문 · 숫자는 낱말로 자른다(형태소 분석기 없이 쓸 수 있게). stop: 질문에 흔한 두 글자(까지, 언제 …)를 뺀다."""
    out = []
    for w in re.findall(r"[0-9A-Za-z]+|[가-힣]+", str(s).lower()):
        out += [w] if not re.match(r"[가-힣]", w) else ([w] if len(w) == 1 else [w[i:i + 2] for i in range(len(w) - 1)])
    return [t for t in out if t not in STOP] if stop else out


def build_kb(manual, troubleshoot):
    """찾을 문서 조각: 설명서는 절 안의 소제목 단위로, 조치 안내는 항목 하나씩."""
    docs = []
    for sec in (manual or {}).get("sections", []):
        head, buf = sec["title"], []
        def flush(h=None):
            if buf: docs.append({"src": "설명서", "id": sec["id"], "title": head if head == sec["title"] else f"{sec['title']} · {head}", "text": " ".join(buf), "page": sec.get("page")})
        for b in sec.get("blocks", []):
            if b.get("type") == "h": flush(); head, buf = b["text"], []
            elif b.get("type") in ("p", "note"): buf.append(b["text"])
            elif b.get("type") == "steps": buf += b.get("items", [])
            elif b.get("type") == "table": buf += [" ".join(map(str, r)) for r in b.get("rows", [])]
        flush()
    for it in (troubleshoot or {}).get("items", []):
        docs.append({"src": "조치 안내", "id": it["id"], "title": it["title"], "text": " ".join([it.get("meaning", ""), it.get("danger", "")] + it.get("steps", []) + [it.get("done", ""), it.get("call", "")]), "page": None})
    df = {}
    for d in docs:
        d["tok"] = _toks(d["title"] + " " + d["title"] + " " + d["text"])          # 제목은 두 번 센다(제목이 맞으면 더 앞에)
        for t in set(d["tok"]): df[t] = df.get(t, 0) + 1
    return {"docs": docs, "df": df, "n": len(docs), "avg": sum(len(d["tok"]) for d in docs) / max(1, len(docs))}


SYN = (("끊", "두절 차단"), ("멈", "정지"), ("배터리", "ESS 충전율"), ("발전기", "디젤"), ("기름", "연료"), ("안 사라", "복귀 확인"), ("고장", "트립 이상"))      # 운용자가 흔히 쓰는 말 → 문서의 낱말


def search(kb, q, k=3, floor=4.0):
    """BM25 점수로 가장 맞는 조각 k개. 점수가 floor 아래이거나 1등의 절반에 못 미치면 버린다(엉뚱한 절을 붙이지 않게)."""
    qt = _toks(q + " " + " ".join(v for k_, v in SYN if k_ in q), stop=True); out = []
    for d in kb["docs"]:
        tf = {}
        for t in d["tok"]: tf[t] = tf.get(t, 0) + 1
        s = 0.0
        for t in set(qt):
            if t in tf:
                idf = math.log(1 + (kb["n"] - kb["df"][t] + 0.5) / (kb["df"][t] + 0.5)); s += idf * tf[t] * 2.2 / (tf[t] + 1.2 * (0.25 + 0.75 * len(d["tok"]) / kb["avg"]))
        s += 1.5 * len(set(qt) & set(_toks(d["title"])))                             # 제목에 든 낱말은 더 친다
        if s > 0: out.append((s, d))
    out.sort(key=lambda x: -x[0]); top = out[0][0] if out else 0.0
    floor *= min(1.0, kb["n"] / 100.0)                                                 # 문서가 적으면(시험용 작은 묶음) 문턱도 낮춘다
    return [d for sc, d in out[:k] if sc >= max(floor, top * 0.5)]


ASKW = r"지금|현재|상태|요약|어때|왜|원인|무슨 일|경보가?|떴어|언제까지|버텨|뭐 해|무엇을|할 일|어떻게 해|\?"
INTENT = (("now", r"지금|현재|상태|요약|어때"), ("why", r"왜|원인|무슨 일|경보"), ("ess", r"충전|ESS|배터리|방전|언제까지"), ("fuel", r"연료|기름|경유|보충|수소"), ("todo", r"뭐 해|무엇을|할 일|조치|어떻게 해"))


def _state_lines(hit, ctx, items):
    """질문의 뜻(상황 · 원인 · 충전 · 연료 · 할 일)에 맞춰 지금 상태로 답할 줄들."""
    lines = []; k = ctx.get("kpi") or {}
    if hit & {"now", "why", "todo"}: lines.append(summary(ctx, items))
    if hit & {"why", "todo"}:
        lines += [f"[{LEVEL_KO[x['level']]}] {x['title']} — {x['why'][0]}" + (f" → {x['do'][0]}" if x["do"] else "") for x in items[:4]] or ["지금은 권고할 일이 없습니다."]
    if "ess" in hit:
        o = ess_outlook(ctx); tail = "예측을 아직 쓸 수 없습니다." if o is None else f"예측상 약 {o['h']:.1f}시간 뒤 하한에 닿습니다({o['basis']})." if o["h"] is not None else f"예측으로는 {o['basis']}."
        lines.append(f"ESS 충전율 {k.get('soc', 0):.0f}%. " + tail)
    if "fuel" in hit:
        lines += [f"{nm}: 잔량 {pct:.0f}%, 정격 운전 기준 약 {h:.1f}시간" for _, nm, pct, _, h in ctx.get("fuel", []) if h is not None] or ["연료 잔량 값을 읽지 못했습니다."]
        if k.get("h2_h") is not None: lines.append(f"수소: {k.get('h2', 0):.0f} Nm³, 연료전지 정격 운전 기준 약 {k['h2_h']:.1f}시간")
    return lines


def answer(q, ctx, items, kb):
    """질문 하나에 답한다: 지금 상태로 답할 것을 먼저, 이어서 설명서 · 조치 안내에서 찾은 것. 반환: {lines, sources}."""
    q = str(q or "").strip()[:200]; src = []
    if not q: return {"lines": ["질문을 적어 주세요. 예: 지금 상태 어때? / 왜 경보가 떴어? / ESS 언제까지 버텨? / 연료 언제 보충해?"], "sources": []}
    lines = _state_lines({n for n, p in INTENT if re.search(p, q, re.I)}, ctx, items)
    rest = re.sub(ASKW, " ", q)                                                                 # 상태를 묻는 말을 빼고 남은 낱말(주제어)로만 문서를 찾는다
    if not _toks(rest, stop=True): rest = "" if lines else q
    for d in search(kb, rest, 2 if lines else 3, 6.0 if lines else 4.0) if kb and rest else []:   # 상태로 답했으면 문서는 확실히 맞는 것만
        src.append({"src": d["src"], "id": d["id"], "title": d["title"], "page": d["page"]})
        if len(lines) < 8: lines.append(f"({d['src']}: {d['title']}) " + d["text"][:180] + ("…" if len(d["text"]) > 180 else ""))
    return {"lines": lines or ["설명서와 조치 안내에서 맞는 내용을 찾지 못했습니다. 다른 낱말로 물어 보세요."], "sources": src}
