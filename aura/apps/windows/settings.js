"use strict";
const FIELDS = [
  ["ANTHROPIC_API_KEY", "Claude API 키 (Claude 엔진을 고를 때만)"],
  ["OPENAI_API_KEY", "OpenAI API 키 (다른 AI 협업, 선택)"],
  ["GEMINI_API_KEY", "Google Gemini API 키 (다른 AI 협업, 선택)"],
  ["OLLAMA_URL", "로컬 AI 주소 (Ollama, 예: http://localhost:11434, 선택)"],
  ["GOOGLE_CLIENT_ID", "Google OAuth 클라이언트 ID (Gmail·캘린더, 선택)"],
  ["GOOGLE_CLIENT_SECRET", "Google OAuth 클라이언트 보안 비밀 (선택)"],
  ["GITHUB_TOKEN", "GitHub 토큰 (선택)"],
  ["AURA_NTFY_TOPIC", "ntfy 알림 주제 이름 (선택, 추측하기 어려운 이름)"],
];
const $ = (s) => document.querySelector(s);

(async () => {
  if (new URLSearchParams(location.search).get("first") === "1") $("#welcome").hidden = false;
  const s = await window.settingsApi.get();
  $("#mode-" + s.mode).checked = true;
  $("#engine-" + s.engine).checked = true;
  $("#localModel").value = s.localModel;
  $("#remoteUrl").value = s.remoteUrl || "";
  $("#allowLan").checked = s.allowLan;
  $("#autostart").checked = s.autostart;
  for (const [k, label] of FIELDS) {
    const l = document.createElement("label");
    l.textContent = label;
    if (s.has[k]) { const b = document.createElement("span"); b.className = "set"; b.textContent = "● 저장됨"; l.append(b); }
    const i = document.createElement("input");
    i.type = "password"; i.id = k; i.autocomplete = "off";
    $("#secrets").append(l, i);
  }
  if (!s.encryption) $("#err").textContent = "경고: 이 PC에서 암호화 저장소를 사용할 수 없어 비밀값을 저장할 수 없습니다.";
})();

$("#get-ollama").onclick = () => window.settingsApi.openOllama();

$("#save").onclick = async () => {
  $("#err").textContent = "";
  const secrets = {};
  for (const [k] of FIELDS) { const v = $("#" + k).value.trim(); if (v) secrets[k] = v; }
  try {
    await window.settingsApi.save({
      mode: document.querySelector("input[name=mode]:checked").value,
      remoteUrl: $("#remoteUrl").value,
      allowLan: $("#allowLan").checked,
      engine: document.querySelector("input[name=engine]:checked").value,
      localModel: $("#localModel").value,
      autostart: $("#autostart").checked,
      secrets,
    });
    window.close();
  } catch (e) { $("#err").textContent = e.message; }
};
