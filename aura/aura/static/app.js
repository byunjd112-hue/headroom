"use strict";
// AURA 웹앱 (PC·휴대폰 공용 PWA). 모든 텍스트는 textContent로 넣어 XSS를 막는다.

const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);
const state = { token: localStorage.getItem("aura_token"), cid: null, busy: false };

function el(tag, props = {}, ...children) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === "class") e.className = v;
    else if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v);
  }
  for (const c of children.flat()) if (c != null) e.append(c instanceof Node ? c : String(c));
  return e;
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${state.token}`, ...(opts.headers || {}) },
    body: opts.body ? JSON.stringify(opts.body) : undefined,
  });
  if (res.status === 401) { logout(); throw new Error("인증 만료"); }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `오류 ${res.status}`);
  return data;
}
const fmt = (t) => (t ? new Date(t * 1000).toLocaleString("ko-KR") : "-");

// ---------------- 로그인 / 기기 연결 ----------------
function showLogin() { $("#login").classList.remove("hidden"); $("#app").classList.add("hidden"); }
function logout() { localStorage.removeItem("aura_token"); state.token = null; showLogin(); }

$("#pair-btn").onclick = async () => {
  $("#login-err").textContent = "";
  try {
    const res = await fetch("/api/pair", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: $("#pair-code").value, device_name: $("#pair-name").value || navigator.platform || "device" }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error);
    login(d.token);
  } catch (e) { $("#login-err").textContent = e.message; }
};
$("#token-btn").onclick = () => login($("#token-input").value.trim());

async function login(token) {
  state.token = token;
  try {
    await api("/api/status");
    localStorage.setItem("aura_token", token);
    $("#login").classList.add("hidden");
    $("#app").classList.remove("hidden");
    boot();
  } catch (e) { $("#login-err").textContent = "로그인 실패: " + e.message; }
}

// ---------------- 내비게이션 ----------------
const loaders = {};
$$(".nav button").forEach((b) => (b.onclick = () => go(b.dataset.view)));
function go(view) {
  // 휴대폰: 이미 '대화' 화면에서 다시 누르면 대화 목록을 열고 닫는다
  const layout = $(".chat-layout");
  if (view === "chat" && $("#view-chat").classList.contains("active")) layout.classList.toggle("show-convs");
  else layout.classList.remove("show-convs");
  $$(".nav button").forEach((b) => b.classList.toggle("active", b.dataset.view === view));
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === "view-" + view));
  loaders[view]?.();
}

// ---------------- 상태 HUD / 알림 ----------------
async function refreshStatus() {
  try {
    const s = await api("/api/status");
    $("#hud").replaceChildren(
      el("span", {}, el("i", { class: "dot" }), "ONLINE · ", el("b", {}, s.device)),
      el("span", {}, "MODEL ", el("b", {}, s.model)),
      el("span", {}, "MEMORY ", el("b", {}, s.memories)),
      el("span", {}, "AUTO ", el("b", {}, s.automations)),
      el("span", {}, "DEVICES ", el("b", {}, s.devices)),
    );
    setBadge("#badge-approvals", s.pending_approvals);
    setBadge("#badge-notif", s.unread);
  } catch {}
}
function setBadge(sel, n) { const b = $(sel); b.textContent = n; b.classList.toggle("hidden", !n); }

$("#notif-btn").onclick = async () => {
  const p = $("#notif-panel");
  if (!p.classList.contains("hidden")) return p.classList.add("hidden");
  const list = await api("/api/notifications");
  p.replaceChildren(...(list.length ? list.map((n) => el("div", { class: "item" }, el("b", {}, n.title), el("div", {}, n.body || ""), el("small", {}, fmt(n.created)))) : [el("div", { class: "item" }, "알림 없음")]));
  p.classList.remove("hidden");
  await api("/api/notifications/read", { method: "POST" });
  refreshStatus();
};

// ---------------- 대화 ----------------
function addMsg(role, text, tools = []) {
  $("#empty")?.classList.add("hidden");
  const m = el("div", { class: "msg " + role }, text || "");
  if (tools.length) m.append(el("span", { class: "tools" }, "⚡ " + tools.join(" · ")));
  if (role === "assistant" && text) {
    const fb = el("div", { class: "fb" },
      el("button", { title: "좋아요", onclick: () => feedback(1) }, "👍"),
      el("button", { title: "별로예요", onclick: () => feedback(-1) }, "👎"));
    m.append(fb);
  }
  $("#messages").append(m);
  $("#messages").scrollTop = $("#messages").scrollHeight;
  return m;
}

async function feedback(rating) {
  const note = prompt(rating > 0 ? "어떤 점이 좋았나요? (AURA가 학습합니다, 비워도 됨)" : "어떻게 바뀌면 좋을까요? (AURA가 학습합니다)") || "";
  await api("/api/feedback", { method: "POST", body: { conversation_id: state.cid, rating, note } });
}

function renderInlineApprovals(list) {
  $("#inline-approvals").replaceChildren(...list.map(approvalCard));
}

function handleResult(r) {
  state.cid = r.conversation_id;
  if (r.reply) addMsg("assistant", r.reply);
  renderInlineApprovals(r.approvals || []);
  refreshStatus();
  loadConvs();
}

$("#composer").onsubmit = async (e) => {
  e.preventDefault();
  const text = $("#input").value.trim();
  if (!text || state.busy) return;
  $("#input").value = "";
  autoGrow();
  addMsg("user", text);
  const waiting = addMsg("pending", "AURA 사고 중 ");
  state.busy = true;
  document.body.classList.add("thinking");
  try {
    handleResult(await api("/api/chat", { method: "POST", body: { message: text, conversation_id: state.cid } }));
  } catch (err) {
    addMsg("assistant", "⚠ " + err.message);
  } finally {
    waiting.remove();
    state.busy = false;
    document.body.classList.remove("thinking");
  }
};
const autoGrow = () => { const t = $("#input"); t.style.height = "auto"; t.style.height = Math.min(t.scrollHeight, 180) + "px"; };
$("#input").addEventListener("input", autoGrow);
$("#input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("#composer").requestSubmit(); }
});
$$(".chip").forEach((c) => (c.onclick = () => { $("#input").value = c.textContent; $("#composer").requestSubmit(); }));

$("#new-chat").onclick = () => {
  state.cid = null;
  $("#messages").replaceChildren($("#empty"));
  $("#empty").classList.remove("hidden");
  $("#inline-approvals").replaceChildren();
  loadConvs();
};

async function loadConvs() {
  const list = await api("/api/conversations");
  $("#conv-list").replaceChildren(...list.map((c) => el("li", {
    class: (c.id === state.cid ? "active " : "") + (c.waiting ? "waiting" : ""),
    onclick: () => openConv(c.id),
  }, c.title || "(제목 없음)")));
}

async function openConv(id) {
  $(".chat-layout").classList.remove("show-convs");
  const c = await api("/api/conversations/" + id);
  state.cid = id;
  $("#messages").replaceChildren($("#empty"));
  $("#empty").classList.add("hidden");
  for (const m of c.messages) if (m.text || (m.tools && m.tools.length)) addMsg(m.role, m.text, m.tools || []);
  renderInlineApprovals(c.approvals);
  loadConvs();
}
loaders.chat = loadConvs;

// 음성 입력 (브라우저 지원 시)
const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
if (SR) {
  const rec = new SR();
  rec.lang = "ko-KR";
  rec.interimResults = false;
  rec.onresult = (e) => { $("#input").value += e.results[0][0].transcript; autoGrow(); };
  rec.onend = () => $("#mic").classList.remove("live");
  $("#mic").onclick = () => { $("#mic").classList.add("live"); rec.start(); };
} else {
  $("#mic").classList.add("hidden");
}

// ---------------- 승인 ----------------
function approvalCard(a) {
  return el("div", { class: "card glass approval" },
    el("h4", {}, "⛨ 승인 요청 · " + a.tool),
    el("div", { class: "meta" }, fmt(a.created)),
    el("pre", {}, JSON.stringify(a.input, null, 2)),
    el("div", { class: "actions" },
      el("button", { class: "btn ok", onclick: () => decide(a.id, true) }, "승인하고 실행"),
      el("button", { class: "btn danger", onclick: () => decide(a.id, false) }, "거절")));
}
async function decide(id, approve) {
  if (approve && !confirm("이 작업을 실행할까요?")) return;
  document.body.classList.add("thinking");
  try {
    const r = await api("/api/approvals/" + id, { method: "POST", body: { approve } });
    if (r.conversation_id === state.cid) handleResult(r);
    else refreshStatus();
    loaders.approvals();
  } catch (e) { alert(e.message); }
  finally { document.body.classList.remove("thinking"); }
}
loaders.approvals = async () => {
  const list = await api("/api/approvals");
  $("#approval-list").replaceChildren(...(list.length ? list.map(approvalCard) : [el("p", { class: "hint" }, "대기 중인 승인이 없습니다.")]));
};

// ---------------- 기억 ----------------
const KIND = { fact: "사실", preference: "선호", procedure: "절차", goal: "목표", feedback: "피드백" };
loaders.memory = async () => {
  const list = await api("/api/memories");
  $("#memory-list").replaceChildren(...list.map((m) => el("div", { class: "card glass" },
    el("div", {}, el("span", { class: "tag" }, KIND[m.kind] || m.kind), el("span", { class: "tag" }, "★".repeat(m.importance))),
    el("div", {}, m.content),
    el("div", { class: "meta" }, `${fmt(m.created)} · 참조 ${m.hits}회`),
    el("div", { class: "actions" }, el("button", { class: "btn small danger", onclick: async () => { await api("/api/memories/" + m.id, { method: "DELETE" }); loaders.memory(); } }, "삭제")))));
};
$("#memory-form").onsubmit = async (e) => {
  e.preventDefault();
  await api("/api/memories", { method: "POST", body: { content: $("#memory-input").value, kind: $("#memory-kind").value, importance: 4 } });
  $("#memory-input").value = "";
  loaders.memory();
};

// ---------------- 자동화 ----------------
loaders.automations = async () => {
  const list = await api("/api/automations");
  $("#auto-list").replaceChildren(...list.map((a) => el("div", { class: "card glass" },
    el("div", {}, el("span", { class: "tag" }, a.schedule), el("b", {}, a.name)),
    el("div", {}, a.prompt),
    el("div", { class: "meta" }, `다음: ${fmt(a.next_run)} · 최근: ${fmt(a.last_run)}`),
    a.last_result ? el("pre", {}, a.last_result) : null,
    el("div", { class: "actions" },
      el("button", { class: "btn small", onclick: async () => { await api(`/api/automations/${a.id}`, { method: "PATCH", body: { enabled: !a.enabled } }); loaders.automations(); } }, a.enabled ? "일시정지" : "재개"),
      el("button", { class: "btn small", onclick: async (ev) => { ev.target.textContent = "실행 중…"; await api(`/api/automations/${a.id}/run`, { method: "POST" }); loaders.automations(); } }, "지금 실행"),
      el("button", { class: "btn small danger", onclick: async () => { if (confirm("삭제할까요?")) { await api(`/api/automations/${a.id}`, { method: "DELETE" }); loaders.automations(); } } }, "삭제")))));
};
$("#auto-form").onsubmit = async (e) => {
  e.preventDefault();
  try {
    await api("/api/automations", { method: "POST", body: { name: $("#auto-name").value, schedule: $("#auto-schedule").value, prompt: $("#auto-prompt").value } });
    e.target.reset();
    loaders.automations();
  } catch (err) { alert(err.message); }
};

// ---------------- 장치 ----------------
loaders.devices = async () => {
  const list = await api("/api/devices");
  $("#device-list").replaceChildren(...list.map((d) => el("div", { class: "card glass" },
    el("div", {}, el("span", { class: "tag" }, d.kind), el("b", {}, d.name)),
    el("div", { class: "meta" }, d.config.url || d.config.base_url),
    el("div", { class: "meta" }, "허용 동작: " + ((d.config.actions || []).join(", ") || "전체")),
    el("div", { class: "actions" }, el("button", { class: "btn small danger", onclick: async () => { await api("/api/devices/" + d.id, { method: "DELETE" }); loaders.devices(); } }, "삭제")))));
};
$("#device-form").onsubmit = async (e) => {
  e.preventDefault();
  const kind = $("#dev-kind").value;
  const url = $("#dev-url").value;
  try {
    await api("/api/devices", { method: "POST", body: {
      name: $("#dev-name").value, kind,
      url: kind === "webhook" ? url : null, base_url: kind === "home_assistant" ? url : null,
      token_env: $("#dev-token-env").value || null,
      actions: $("#dev-actions").value.split(",").map((s) => s.trim()).filter(Boolean),
    } });
    e.target.reset();
    loaders.devices();
  } catch (err) { alert(err.message); }
};

// ---------------- 기능 확장 ----------------
const SKILL_STATUS = { proposed: "검토 대기", active: "활성", rejected: "거절됨" };
loaders.skills = async () => {
  const list = await api("/api/skills");
  $("#skill-list").replaceChildren(...(list.length ? list.map((s) => el("div", { class: "card glass" },
    el("div", {}, el("span", { class: "tag" }, SKILL_STATUS[s.status]), el("b", {}, s.name)),
    el("div", {}, s.description),
    el("pre", {}, `${s.spec.method} ${s.spec.url_template}`),
    el("div", { class: "actions" },
      s.status !== "active" ? el("button", { class: "btn small ok", onclick: () => setSkill(s.id, "active") }, "활성화") : el("button", { class: "btn small", onclick: () => setSkill(s.id, "proposed") }, "비활성화"),
      s.status !== "rejected" ? el("button", { class: "btn small danger", onclick: () => setSkill(s.id, "rejected") }, "거절") : null))) : [el("p", { class: "hint" }, "아직 제안된 기능이 없습니다. 대화 중 필요한 기능이 생기면 AURA가 제안합니다.")]));
};
async function setSkill(id, status) {
  if (status === "active" && !confirm("이 기능을 활성화할까요? AURA가 해당 주소로 요청할 수 있게 됩니다.")) return;
  await api("/api/skills/" + id, { method: "POST", body: { status } });
  loaders.skills();
}

// ---------------- 보안 ----------------
$("#gen-code").onclick = async () => {
  const r = await api("/api/pairing-code", { method: "POST" });
  $("#pair-display").textContent = r.code;
  setTimeout(() => ($("#pair-display").textContent = ""), r.expires_in * 1000);
};
loaders.security = async () => {
  const [tokens, audit] = await Promise.all([api("/api/tokens"), api("/api/audit")]);
  $("#token-list").replaceChildren(...tokens.map((t) => el("div", { class: "card glass" },
    el("div", {}, el("b", {}, t.name), t.current ? el("span", { class: "tag" }, "현재 기기") : null, t.revoked ? el("span", { class: "tag" }, "차단됨") : null),
    el("div", { class: "meta" }, `연결 ${fmt(t.created)} · 최근 ${fmt(t.last_used)}`),
    !t.revoked && !t.current ? el("div", { class: "actions" }, el("button", { class: "btn small danger", onclick: async () => { if (confirm(t.name + " 접근을 차단할까요?")) { await api("/api/tokens/" + t.id, { method: "DELETE" }); loaders.security(); } } }, "접근 차단")) : null)));
  $("#audit-list").replaceChildren(...audit.map((a) => el("div", {}, `${fmt(a.ts)}  `, el("b", {}, a.actor), `  ${a.action}  ${a.detail || ""}`)));
};

// ---------------- 시작 ----------------
function boot() {
  refreshStatus();
  loadConvs();
  setInterval(refreshStatus, 15000);
}
if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
if (state.token) login(state.token); else showLogin();
