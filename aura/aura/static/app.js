"use strict";
// AURA 웹앱 (PC·휴대폰 공용 PWA). 모든 텍스트는 textContent로 넣어 XSS를 막는다.

const $ = (s) => document.querySelector(s);
const $$ = (s) => document.querySelectorAll(s);
const state = { token: localStorage.getItem("aura_token"), base: localStorage.getItem("aura_base") || "", cid: null, busy: false };
// 실행 환경: 웹(PWA) / 윈도우 앱(Electron, window.auraNative) / 휴대폰 앱(Capacitor)
const native = window.auraNative || null;
const cap = window.Capacitor && window.Capacitor.isNativePlatform && window.Capacitor.isNativePlatform() ? window.Capacitor : null;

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
  const res = await fetch(state.base + path, {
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
function showLogin() {
  $("#login").classList.remove("hidden"); $("#app").classList.add("hidden");
  // 휴대폰 앱은 화면이 앱 안에 있으므로 서버 주소를 입력받는다
  if (cap) { $("#server-field").classList.remove("hidden"); $("#server-url").value = state.base; }
}
function setBase() {
  if (!cap) return;
  state.base = $("#server-url").value.trim().replace(/\/+$/, "");
  localStorage.setItem("aura_base", state.base);
}
function logout() { localStorage.removeItem("aura_token"); state.token = null; showLogin(); }

$("#pair-btn").onclick = async () => {
  $("#login-err").textContent = "";
  setBase();
  try {
    const res = await fetch(state.base + "/api/pair", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: $("#pair-code").value, device_name: $("#pair-name").value || navigator.platform || "device" }),
    });
    const d = await res.json();
    if (!res.ok) throw new Error(d.error);
    login(d.token);
  } catch (e) { $("#login-err").textContent = e.message; }
};
$("#token-btn").onclick = () => { setBase(); login($("#token-input").value.trim()); };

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
      el("span", {}, el("i", { class: "live-dot" + (state.live ? " on" : "") }), state.live ? "LIVE · " : "ONLINE · ", el("b", {}, s.device)),
      el("span", {}, "MODEL ", el("b", {}, s.model)),
      el("span", {}, "MEMORY ", el("b", {}, s.memories)),
      el("span", {}, "AUTO ", el("b", {}, s.automations)),
      el("span", {}, "DEVICES ", el("b", {}, s.devices)),
    );
    setBadge("#badge-approvals", s.pending_approvals + (s.needs || 0));
    setBadge("#badge-notif", s.unread);
    if (s.unread) popNative();
  } catch {}
}

// 새 알림을 기기 알림으로 띄운다 (윈도우: 시스템 알림 / 휴대폰 앱: 로컬 알림)
async function popNative() {
  const seen = Number(localStorage.getItem("aura_seen") || 0);
  const list = (await api("/api/notifications")).filter((n) => !n.read && n.created > seen);
  if (!list.length) return;
  localStorage.setItem("aura_seen", String(Math.max(...list.map((n) => n.created))));
  for (const n of list.slice(0, 3)) {
    if (native) native.notify(n.title, n.body || "");
    else if (cap && cap.Plugins.LocalNotifications) {
      await cap.Plugins.LocalNotifications.requestPermissions();
      await cap.Plugins.LocalNotifications.schedule({ notifications: [{ id: Math.floor(Math.random() * 1e9), title: n.title, body: n.body || "" }] });
    } else if (document.hidden && "Notification" in window && Notification.permission === "granted") {
      new Notification(n.title, { body: n.body || "", icon: "/static/icon.svg" });
    }
  }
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
  const r = await api("/api/feedback", { method: "POST", body: { conversation_id: state.cid, rating, note } });
  if (r.learning) addMsg("pending", "AURA가 지금 바로 돌아보고 배우는 중… 끝나면 알림으로 알려드려요");
}

function renderInlineApprovals(list) {
  $("#inline-approvals").replaceChildren(...list.map(approvalCard));
}

function handleResult(r, tools = []) {
  state.cid = r.conversation_id;
  if (r.reply || tools.length) addMsg("assistant", r.reply, tools);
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
  let live = null, toolsUsed = [];
  try {
    await streamChat(text, (ev) => {
      if (ev.type === "text") {
        if (!live) { waiting.remove(); live = el("div", { class: "msg assistant" }); $("#messages").append(live); }
        live.append(ev.text);
      } else if (ev.type === "round" && live) {
        live.append("\n\n");
      } else if (ev.type === "tool") {
        toolsUsed.push(ev.name);
        waiting.textContent = "⚡ " + toolsUsed.join(" · ") + " ";
      }
      $("#messages").scrollTop = $("#messages").scrollHeight;
    }, (res) => {
      if (live) live.remove();
      handleResult(res, toolsUsed);
    });
  } catch (err) {
    const m = addMsg("assistant", (err.code && err.code !== "error" ? "" : "⚠ ") + err.message);
    if (err.code === "api_key" && window.auraNative && window.auraNative.openSettings && m) {
      m.append(el("div", { class: "actions" },
        el("button", { class: "btn primary", onclick: () => window.auraNative.openSettings() }, "⚙ 설정 열기 (API 키 입력)")));
    }
    if (err.code === "local_ai" && m) {
      const url = "https://ollama.com/download";
      m.append(el("div", { class: "actions" }, window.auraNative && window.auraNative.openExternal
        ? el("button", { class: "btn primary", onclick: () => window.auraNative.openExternal(url) }, "⬇ Ollama 무료 다운로드")
        : el("a", { class: "btn primary", href: url, target: "_blank", rel: "noopener" }, "⬇ Ollama 무료 다운로드")));
    }
    refreshStatus();
  } finally {
    waiting.remove();
    state.busy = false;
    document.body.classList.remove("thinking");
  }
};

// 실시간 스트리밍: 서버가 한 줄씩 보내는 JSON 이벤트를 읽는다
async function streamChat(message, onEvent, onDone) {
  const res = await fetch(state.base + "/api/chat/stream", {
    method: "POST",
    headers: { "Content-Type": "application/json", Authorization: `Bearer ${state.token}` },
    body: JSON.stringify({ message, conversation_id: state.cid }),
  });
  if (res.status === 401) { logout(); throw new Error("인증 만료"); }
  if (!res.ok || !res.body) throw new Error((await res.json().catch(() => ({}))).error || `오류 ${res.status}`);
  const reader = res.body.getReader();
  const dec = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += dec.decode(value, { stream: true });
    let i;
    while ((i = buf.indexOf("\n")) >= 0) {
      const line = buf.slice(0, i); buf = buf.slice(i + 1);
      if (!line.trim()) continue;
      const ev = JSON.parse(line);
      if (ev.type === "error") throw Object.assign(new Error(ev.error), { code: ev.code });
      if (ev.type === "done") return onDone(ev);
      onEvent(ev);
    }
  }
  throw new Error("연결이 끊어졌습니다");
}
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
function needCard(n) {
  const KIND_KO = { credential: "키 필요", permission: "권한 필요", setting: "설정 확인", information: "정보 필요", review: "검토 필요", other: "요청" };
  return el("div", { class: "card glass need" },
    el("h4", {}, "✦ " + n.title),
    el("div", {}, el("span", { class: "tag" }, KIND_KO[n.kind] || n.kind), n.count > 1 ? el("span", { class: "tag" }, `${n.count}회`) : null),
    el("div", {}, n.detail),
    el("div", { class: "meta" }, `${n.source === "auto-check" ? "자동 점검" : n.source === "reflect" ? "자기 성찰" : "작업 중"} · ${fmt(n.updated)}`),
    el("div", { class: "actions" },
      el("button", { class: "btn small ok", onclick: () => resolveNeed(n.id, "done") }, "해결했어요"),
      el("button", { class: "btn small", onclick: () => resolveNeed(n.id, "dismissed") }, "필요 없어요")));
}
async function resolveNeed(id, status) {
  await api("/api/needs/" + id, { method: "POST", body: { status } });
  loaders.approvals(); refreshStatus();
}
loaders.approvals = async () => {
  const needs = await api("/api/needs");
  $("#need-list").replaceChildren(...(needs.length ? needs.map(needCard) : [el("p", { class: "hint" }, "지금은 막힌 곳이 없습니다.")]));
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

$("#reflect-btn").onclick = async (e) => {
  e.target.textContent = "정리 중… (1~2분)"; e.target.disabled = true;
  try { const r = await api("/api/reflect", { method: "POST" }); showReflect(r); loaders.memory(); }
  catch (err) { alert(err.message); }
  finally { e.target.textContent = "지금 학습 정리"; e.target.disabled = false; }
};
function showReflect(r) {
  if (!r) return $("#reflect-summary").replaceChildren("아직 성찰 기록이 없습니다.");
  const a = r.applied || {};
  $("#reflect-summary").replaceChildren(el("b", {}, r.summary), el("br"),
    `기억 +${a.memories || 0} · 자동화 제안 ${a.automations || 0} · 기능 제안 ${a.skills || 0} · ${fmt(r.at)}`);
}
const loadMemory = loaders.memory;
loaders.memory = async () => { loadMemory(); showReflect(await api("/api/reflect")); };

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

// ---------------- PC 자료 색인 ----------------
async function loadIndex() {
  const st = await api("/api/index");
  $("#index-list").replaceChildren(...st.roots.map((r) => el("div", { class: "card glass" },
    el("b", {}, r.path),
    el("div", { class: "meta" }, `파일 ${r.files}개 · 마지막 색인 ${fmt(r.last_scan)}`),
    el("div", { class: "actions" }, el("button", { class: "btn small danger", onclick: async () => { await api("/api/index/roots/" + r.id, { method: "DELETE" }); loadIndex(); } }, "색인에서 제외")))));
}
$("#index-form").onsubmit = async (e) => {
  e.preventDefault();
  try { await api("/api/index/roots", { method: "POST", body: { path: $("#index-path").value } }); $("#index-path").value = ""; setTimeout(loadIndex, 1500); loadIndex(); }
  catch (err) { alert(err.message); }
};
$("#index-rescan").onclick = async () => { await api("/api/index/rescan", { method: "POST" }); loadIndex(); };
$("#index-search-form").onsubmit = async (e) => {
  e.preventDefault();
  const hits = await api("/api/index/search?q=" + encodeURIComponent($("#index-q").value));
  $("#index-results").replaceChildren(...(hits.length ? hits.map((h) => el("div", { class: "card glass" }, el("b", {}, h.name), el("div", { class: "meta" }, h.path), el("div", {}, h.snippet))) : [el("p", { class: "hint" }, "결과 없음")]));
};
const loadDevices = loaders.devices;
loaders.devices = () => { loadDevices(); loadIndex(); };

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
async function loadIntegrations() {
  const i = await api("/api/integrations");
  const row = (name, status, ...btns) => el("div", { class: "card glass" }, el("div", {}, el("b", {}, name), el("span", { class: "tag" }, status)), el("div", { class: "actions" }, ...btns));
  $("#integration-list").replaceChildren(
    row("Google (Gmail·캘린더)",
      !i.google.configured ? "설정 필요" : i.google.connected ? "연결됨" : "미연결",
      !i.google.configured ? el("span", { class: "meta" }, "서버에 GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET 설정 필요 (README 참고)")
        : i.google.connected ? el("button", { class: "btn small danger", onclick: async () => { await api("/api/google", { method: "DELETE" }); loadIntegrations(); } }, "연결 해제")
        : el("button", { class: "btn small primary", onclick: googleConnect }, "Google 연결")),
    row("GitHub", i.github.configured ? "연결됨" : "설정 필요",
      el("span", { class: "meta" }, i.github.configured ? "알림·이슈·PR 조회, 이슈 생성(승인 필요)" : "서버에 GITHUB_TOKEN 환경변수 설정 필요")),
    row("다른 AI 협업", i.peers.length ? i.peers.map((p) => p.name).join(" · ") : "설정 필요",
      el("span", { class: "meta" }, i.peers.length ? i.peers.map((p) => `${p.name}: ${p.model}${p.local ? " (로컬·자동)" : " (클라우드·승인 필요)"}`).join(" / ")
        : "OPENAI_API_KEY, GEMINI_API_KEY 또는 OLLAMA_URL(로컬 AI)을 설정하면 AURA가 교차 검증에 활용합니다")),
    row("Claude 실시간 공유 (MCP)", "사용 가능",
      el("span", { class: "meta" }, "Claude Desktop/Claude Code에 'aura mcp'를 등록하면 기억과 PC 자료를 Claude와 공유합니다 (README 참고)")),
    row("푸시 알림", [i.push.webpush ? "웹푸시" : null, i.push.ntfy ? "ntfy" : null, native ? "윈도우 알림" : null, cap ? "앱 알림" : null].filter(Boolean).join(" · ") || "앱 실행 중에만",
      i.push.webpush && "serviceWorker" in navigator && "PushManager" in window && !cap ? el("button", { class: "btn small primary", onclick: enableWebPush }, "이 기기 푸시 켜기") : null,
      el("button", { class: "btn small", onclick: () => api("/api/push/test", { method: "POST" }) }, "테스트 알림")),
  );
}
async function googleConnect() {
  const { url } = await api("/api/google/start", { method: "POST" });
  alert("Google 인증은 서버가 실행 중인 PC의 브라우저에서 완료해야 합니다. 새 창이 열립니다.");
  if (native) native.openExternal(url); else window.open(url, "_blank", "noopener");
}
async function enableWebPush() {
  try {
    if ((await Notification.requestPermission()) !== "granted") throw new Error("알림 권한이 거부되었습니다");
    const { public_key } = await api("/api/push/key");
    const reg = await navigator.serviceWorker.ready;
    const key = Uint8Array.from(atob(public_key.replace(/-/g, "+").replace(/_/g, "/") + "==".slice(0, (4 - public_key.length % 4) % 4)), (c) => c.charCodeAt(0));
    const sub = await reg.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key });
    await api("/api/push/subscribe", { method: "POST", body: { subscription: sub.toJSON() } });
    alert("이 기기에서 푸시 알림을 받습니다.");
  } catch (e) { alert("푸시 설정 실패: " + e.message + "\n(HTTPS 주소로 접속해야 합니다)"); }
}

loaders.security = async () => {
  loadIntegrations();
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
  connectLive();
  setInterval(refreshStatus, 60000); // 실시간 연결이 끊겼을 때를 대비한 보조 확인
}

// ---------------- 실시간 연결 ----------------
// 서버가 알림·요청·승인 요청을 즉시 밀어준다. 끊기면 자동 재연결.
async function connectLive() {
  if (state.liveConnecting) return;
  state.liveConnecting = true;
  let backoff = 1000;
  for (;;) {
    try {
      const res = await fetch(state.base + "/api/events", { headers: { Authorization: `Bearer ${state.token}` } });
      if (res.status === 401) { logout(); break; }
      if (!res.ok || !res.body) throw new Error("events " + res.status);
      const reader = res.body.getReader();
      const dec = new TextDecoder();
      let buf = "";
      state.live = true; backoff = 1000; refreshStatus();
      for (;;) {
        const { value, done } = await reader.read();
        if (done) break;
        buf += dec.decode(value, { stream: true });
        let i;
        while ((i = buf.indexOf("\n")) >= 0) {
          const line = buf.slice(0, i); buf = buf.slice(i + 1);
          if (!line.trim()) continue;
          const ev = JSON.parse(line);
          if (ev.type === "notify") {
            refreshStatus();
            if ($("#view-approvals").classList.contains("active")) loaders.approvals();
          }
        }
      }
    } catch {}
    state.live = false; refreshStatus().catch(() => {});
    if (!state.token) break;
    await new Promise((r) => setTimeout(r, backoff));
    backoff = Math.min(backoff * 2, 30000);
  }
  state.liveConnecting = false;
}
if ("serviceWorker" in navigator && !cap) navigator.serviceWorker.register("/sw.js").catch(() => {});
if (!native && !cap && "Notification" in window && Notification.permission === "default") {
  document.addEventListener("click", () => Notification.requestPermission(), { once: true });
}
(async () => {
  // 윈도우 앱은 내장 서버의 토큰을 자동으로 넘겨준다
  if (native && !state.token) { const t = await native.getToken(); if (t) state.token = t; }
  if (state.token) login(state.token); else showLogin();
})();
