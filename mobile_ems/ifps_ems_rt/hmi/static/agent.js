"use strict";
/* AI 도우미(운용 보조): 서버(hmi/agentwatch.py → ifps_ems_rt/agent.py)가 지금 상태로 판단한 권고를 보이고, 질문에 답한다.
   권고는 스냅샷의 agent 로 온다(보기 권한도 본다). 질문 · 채택 · 보류는 운용자 이상(POST /api/agent).
   도우미는 장비를 움직이지 않는다. [제안 지령 선택]은 설비 제어와 같은 선택-실행(sbo) 창을 연다 — 보내는 것은 운용자다. */
const AI = {
  LV: { urgent: ["bad", "긴급"], warn: ["warn", "주의"], info: ["info", "참고"] },
  GO: { overview: "개요", sld: "결선도", ring: "환망", energy: "발전·예측", trends: "추세", control: "설비 제어", loads: "부하 관리", alarms: "경보", comm: "통신 진단" },
  QUICK: ["지금 상태 어때?", "왜 경보가 떴어?", "ESS 언제까지 버텨?", "연료 언제 보충해?", "지금 할 일은?"],
  s() { return (S.snap && S.snap.agent) || { on: false, items: [], n: {}, line: "" }; },
  /* 메뉴의 숫자: 긴급 + 주의 */
  badge() { const b = $("#nb-ai"); if (!b) return; const n = this.s().n || {}, k = (n.urgent || 0) + (n.warn || 0); b.hidden = !k; b.textContent = k; b.classList.toggle("bad", !!n.urgent); },
  async guide(ref, title) {
    await TS.load(); const it = TS.data.items.find(x => x.id === ref);
    TS.open({ key: it ? it.match[0] : ref, text: title });
  },
  async fb(id, verdict) {
    if (!can("operator")) return toast("운용자 로그인이 필요합니다", "bad");
    const r = await api("/api/agent", { op: "feedback", id, verdict });
    if (!r.ok) return toast(r.why || "처리하지 못했습니다", "bad");
    toast(verdict === "adopt" ? "채택을 기록했습니다" : "보류했습니다(정해진 시간 동안 감춤, 더 급해지면 다시 보임)", "ok");
    if (S.snap) S.snap.agent = r.agent; P_AI.sig = ""; P_AI.update();
  },
  card(x) {
    const lv = this.LV[x.level] || ["info", x.level];
    return `<div class="ai-card ${x.level}" data-id="${esc(x.id)}">
      <div class="ai-hd"><span class="pill ${lv[0]}">${lv[1]}</span><b>${esc(x.title)}</b>${x.conf === "추정" ? `<span class="pill" title="예측이나 경향으로 판단한 것">추정</span>` : ""}</div>
      <div class="ai-why">${x.why.map(w => `<div>· ${esc(w)}</div>`).join("")}</div>
      ${x.do.length ? `<ol class="ai-do">${x.do.map(d => `<li>${esc(d)}</li>`).join("")}</ol>` : ""}
      <div class="row ai-act">
        ${x.cmd ? `<button class="btn go sm" data-cmd>제안 지령 선택: ${esc(x.cmd.label)}</button>` : ""}
        ${x.go ? `<a class="btn sm" href="#${x.go}">${esc(this.GO[x.go] || x.go)} 화면</a>` : ""}
        ${x.ref ? `<button class="btn sm" data-ref>조치 안내</button>` : ""}
        <span class="ai-fb"><button class="btn sm" data-fb="adopt" title="권고를 따르기로 함(기록에 남음)">채택</button><button class="btn sm ghost" data-fb="dismiss" title="정해진 시간 동안 감춤(더 급해지면 다시 보임)">보류</button></span>
      </div></div>`;
  },
  async ask(q) {
    q = String(q || "").trim(); if (!q) return;
    if (!can("operator")) return toast("질문은 운용자 로그인 뒤에 할 수 있습니다", "bad");
    const box = $("#aiAns"); box.innerHTML = `<p class="muted">찾는 중…</p>`;
    const r = await api("/api/agent", { op: "ask", q });
    if (!r.ok) { box.innerHTML = `<p class="muted">${esc(r.why || "답하지 못했습니다")}</p>`; return; }
    box.innerHTML = `<div class="ai-q">Q. ${esc(q)}</div>` + r.lines.map(l => `<p>${esc(l)}</p>`).join("")
      + (r.sources.length ? `<div class="ai-src">근거: ${r.sources.map((s, i) => `<a href="#" data-src="${i}">${esc(s.src)} · ${esc(s.title)}</a>`).join(" ")}</div>` : "");
    box.querySelectorAll("[data-src]").forEach(a => a.onclick = e => { e.preventDefault(); const s = r.sources[+a.dataset.src]; if (s.src === "조치 안내") this.guide(s.id, s.title); else P_HELP.open(s.page || s.id); });
  },
};
const P_AI = {
  sig: "",
  mount(m) {
    m.innerHTML = `<div class="pagehd"><h2>AI 도우미</h2><span class="sub">TPCS 안의 자료(계측값, 경보, 무정전 점검, 예측, 조치 안내, 설명서)로 상황을 판단해 할 일을 권함. 외부 연결 없음. 장비는 움직이지 않으며 지령은 운용자가 보냄</span></div>
      <div class="panel" style="margin-bottom:14px"><div class="bd ai-line" id="aiLine">—</div></div>
      <div class="grid ai-grid">
        <div class="panel"><div class="hd"><h3>권고</h3><span class="muted" id="aiCnt"></span></div><div class="bd" id="aiList"></div></div>
        <div class="panel"><div class="hd"><h3>질문하기</h3></div><div class="bd">
          <div class="row" style="gap:8px"><input class="in" id="aiQ" maxlength="200" placeholder="예: ESS 언제까지 버텨?" style="flex:1"><button class="btn pri" id="aiGo">질문</button></div>
          <div class="row ai-quick">${AI.QUICK.map(q => `<button class="btn sm ghost" data-q="${esc(q)}">${esc(q)}</button>`).join("")}</div>
          <div id="aiAns" class="ai-ans"><p class="muted">지금 상태로 답할 것은 계측값과 예측으로, 절차는 사용자 설명서와 조치 안내에서 찾아 답합니다.</p></div>
        </div></div>
      </div>`;
    $("#aiGo").onclick = () => AI.ask($("#aiQ").value);
    $("#aiQ").onkeydown = e => { if (e.key === "Enter") AI.ask($("#aiQ").value); };
    $$("#main [data-q]").forEach(b => b.onclick = () => { $("#aiQ").value = b.dataset.q; AI.ask(b.dataset.q); });
    this.sig = "";
  },
  update() {
    const a = AI.s(); $("#aiLine").textContent = a.on ? (a.line || "판단 준비 중…") : "AI 도우미가 꺼져 있습니다(설정 agent.enabled).";
    $("#aiCnt").textContent = a.muted ? `보류 ${a.muted}건 감춤` : "";
    const sig = JSON.stringify(a.items); if (sig === this.sig) return; this.sig = sig;
    const L = $("#aiList"); L.innerHTML = a.items.length ? a.items.map(x => AI.card(x)).join("") : `<p class="muted">지금 권할 일이 없습니다.</p>`;
    L.querySelectorAll(".ai-card").forEach(c => {
      const x = a.items.find(i => i.id === c.dataset.id); if (!x) return;
      const cb = c.querySelector("[data-cmd]"); if (cb) cb.onclick = () => sbo(x.cmd.dev, x.cmd.cmd, { label: `${x.cmd.label} (AI 도우미 제안)` });
      const rb = c.querySelector("[data-ref]"); if (rb) rb.onclick = () => AI.guide(x.ref, x.title);
      c.querySelectorAll("[data-fb]").forEach(b => b.onclick = () => AI.fb(x.id, b.dataset.fb));
    });
  },
};
