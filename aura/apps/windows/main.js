// AURA 윈도우 앱
// - 내장 AURA 서버를 자동 실행 (파이썬 설치 불필요) 또는 다른 PC의 서버에 원격 접속
// - 시스템 트레이 상주, 윈도우 시작 시 자동 실행, 전역 단축키 Ctrl+Shift+Space
// - API 키 등 비밀값은 Windows 자격 증명 보호(DPAPI, safeStorage)로 암호화 저장
"use strict";

const { app, BrowserWindow, Tray, Menu, Notification, ipcMain, safeStorage, shell, dialog, globalShortcut, nativeImage } = require("electron");
const { spawn, execFileSync } = require("child_process");
const path = require("path");
const fs = require("fs");
const http = require("http");

const PORT = 8787;
const LOCAL = `http://127.0.0.1:${PORT}`;
const ICON = path.join(__dirname, "build", "icon.png");
const userDir = app.getPath("userData");
const cfgPath = path.join(userDir, "config.json");
const SECRET_KEYS = ["ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "OLLAMA_URL", "GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GITHUB_TOKEN", "AURA_NTFY_TOPIC"];

let win = null, tray = null, server = null, quitting = false;

// ---------------- 설정 (비밀값은 암호화) ----------------
function loadCfg() {
  try { return JSON.parse(fs.readFileSync(cfgPath, "utf8")); } catch { return { mode: "local", remoteUrl: "", allowLan: false, secrets: {} }; }
}
function saveCfg(c) { fs.mkdirSync(userDir, { recursive: true }); fs.writeFileSync(cfgPath, JSON.stringify(c, null, 2)); }
function enc(v) { return safeStorage.isEncryptionAvailable() ? safeStorage.encryptString(v).toString("base64") : null; }
function dec(v) { try { return safeStorage.decryptString(Buffer.from(v, "base64")); } catch { return ""; } }
function getSecret(c, k) { return c.secrets && c.secrets[k] ? dec(c.secrets[k]) : ""; }

// ---------------- 내장 서버 ----------------
function serverCommand() {
  const exe = path.join(process.resourcesPath, "server", "aura-server.exe");
  if (app.isPackaged && fs.existsSync(exe)) return { cmd: exe, pre: [] };
  // 개발 모드: 저장소의 파이썬 소스로 실행
  return { cmd: process.platform === "win32" ? "python" : "python3", pre: ["-m", "aura"], cwd: path.join(__dirname, "..", "..") };
}

function serverEnv(c) {
  const env = { ...process.env, AURA_DATA_DIR: path.join(userDir, "data"), AURA_PORT: String(PORT), AURA_HOST: c.allowLan ? "0.0.0.0" : "127.0.0.1", PYTHONIOENCODING: "utf-8" };
  for (const k of SECRET_KEYS) { const v = getSecret(c, k); if (v) env[k] = v; }
  // AI 엔진: 기본은 내 PC의 무료 AI(Ollama). Claude는 사용자가 직접 고르고 키를 넣었을 때만.
  env.AURA_BRAIN = c.engine === "claude" ? "claude" : "local";
  if (c.localModel) env.AURA_LOCAL_MODEL = c.localModel;
  return env;
}

function ensureToken(c) {
  if (c.token) { const t = dec(c.token); if (t) return t; }
  const { cmd, pre, cwd } = serverCommand();
  const out = execFileSync(cmd, [...pre, "init", "--json", "--name", "windows-app"], { env: serverEnv(c), cwd, windowsHide: true }).toString();
  const token = JSON.parse(out.trim().split("\n").pop()).token;
  c.token = enc(token) || undefined;
  saveCfg(c);
  return token;
}

function startServer(c) {
  const { cmd, pre, cwd } = serverCommand();
  const logFile = fs.createWriteStream(path.join(userDir, "server.log"), { flags: "a" });
  server = spawn(cmd, [...pre, "serve"], { env: serverEnv(c), cwd, windowsHide: true });
  server.stdout.pipe(logFile); server.stderr.pipe(logFile);
  server.on("exit", (code) => {
    server = null;
    if (!quitting) new Notification({ title: "AURA 서버가 중지되었습니다", body: `종료 코드 ${code}. 트레이 메뉴에서 다시 시작하세요.` }).show();
  });
}
function stopServer() { if (server) { server.kill(); server = null; } }

function waitHealthy(timeoutMs = 30000) {
  const until = Date.now() + timeoutMs;
  return new Promise((resolve, reject) => {
    const tryOnce = () => {
      http.get(`${LOCAL}/api/health`, (res) => { res.resume(); res.statusCode === 200 ? resolve() : retry(); }).on("error", retry);
    };
    const retry = () => (Date.now() > until ? reject(new Error("서버 시작 시간 초과")) : setTimeout(tryOnce, 400));
    tryOnce();
  });
}

let sessionToken = null;
async function boot() {
  const c = loadCfg();
  if (c.mode === "remote" && c.remoteUrl) { win.loadURL(c.remoteUrl); return; }
  try {
    sessionToken = ensureToken(c);
    startServer(c);
    await waitHealthy();
    win.loadURL(LOCAL);
    if (!c.welcomed || (c.engine === "claude" && !getSecret(c, "ANTHROPIC_API_KEY"))) { c.welcomed = true; saveCfg(c); openSettings(true); }
  } catch (e) {
    dialog.showErrorBox("AURA 시작 실패", `${e.message}\n\n로그: ${path.join(userDir, "server.log")}`);
  }
}

function origin() { const c = loadCfg(); return c.mode === "remote" && c.remoteUrl ? new URL(c.remoteUrl).origin : LOCAL; }

// ---------------- 창 ----------------
function createWindow() {
  win = new BrowserWindow({
    width: 1280, height: 820, minWidth: 380, minHeight: 600,
    backgroundColor: "#05060f", icon: ICON, title: "AURA", autoHideMenuBar: true,
    webPreferences: { preload: path.join(__dirname, "preload.js"), contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  // 보안: AURA 서버 외의 페이지로 이동 금지, 외부 링크는 기본 브라우저로
  win.webContents.on("will-navigate", (e, url) => { if (new URL(url).origin !== origin()) { e.preventDefault(); } });
  win.webContents.setWindowOpenHandler(({ url }) => { if (url.startsWith("https://")) shell.openExternal(url); return { action: "deny" }; });
  win.on("close", (e) => { if (!quitting) { e.preventDefault(); win.hide(); } });
}
function show() { if (!win) return; win.show(); win.focus(); }

let settingsWin = null;
function openSettings(first = false) {
  if (settingsWin) return settingsWin.focus();
  settingsWin = new BrowserWindow({
    width: 560, height: 720, parent: win, backgroundColor: "#05060f", icon: ICON, title: "AURA 설정", autoHideMenuBar: true,
    webPreferences: { preload: path.join(__dirname, "settings-preload.js"), contextIsolation: true, nodeIntegration: false, sandbox: true },
  });
  settingsWin.loadFile("settings.html", { query: { first: first ? "1" : "0" } });
  settingsWin.on("closed", () => (settingsWin = null));
}

// ---------------- IPC ----------------
ipcMain.handle("aura:token", (e) => (e.senderFrame && e.senderFrame.url.startsWith(LOCAL) ? sessionToken : null));
ipcMain.on("aura:settings", (e) => { if (e.senderFrame && e.senderFrame.url.startsWith(LOCAL)) openSettings(); });
ipcMain.on("aura:notify", (_e, title, body) => {
  const n = new Notification({ title: String(title).slice(0, 120), body: String(body).slice(0, 300), icon: ICON });
  n.on("click", show);
  n.show();
});
ipcMain.on("aura:open", (_e, url) => { if (/^https:\/\/(accounts\.google\.com|ollama\.com)\//.test(url)) shell.openExternal(url); });

ipcMain.handle("settings:get", () => {
  const c = loadCfg();
  return { mode: c.mode, remoteUrl: c.remoteUrl, allowLan: c.allowLan, engine: c.engine === "claude" ? "claude" : "local", localModel: c.localModel || "qwen3:8b", autostart: app.getLoginItemSettings().openAtLogin,
    has: Object.fromEntries(SECRET_KEYS.map((k) => [k, !!getSecret(c, k)])), encryption: safeStorage.isEncryptionAvailable() };
});
ipcMain.handle("settings:save", async (_e, s) => {
  const c = loadCfg();
  if (s.allowLan && !c.allowLan) {
    const { response } = await dialog.showMessageBox(settingsWin, {
      type: "warning", buttons: ["취소", "허용"], defaultId: 0, cancelId: 0, title: "휴대폰 접속 허용",
      message: "같은 네트워크/VPN의 다른 기기가 이 PC의 AURA에 접속할 수 있게 됩니다.",
      detail: "연결 코드로 승인한 기기만 사용할 수 있습니다. 공용 와이파이에서는 켜지 말고, 밖에서 쓰려면 Tailscale을 사용하세요.",
    });
    if (response !== 1) s.allowLan = false;
  }
  c.mode = s.mode === "remote" ? "remote" : "local";
  c.remoteUrl = (s.remoteUrl || "").trim();
  if (c.mode === "remote" && !/^https?:\/\//.test(c.remoteUrl)) throw new Error("원격 서버 주소가 올바르지 않습니다");
  c.allowLan = !!s.allowLan;
  c.engine = s.engine === "claude" ? "claude" : "local";
  if (c.engine === "claude" && !getSecret(c, "ANTHROPIC_API_KEY") && !(s.secrets && s.secrets.ANTHROPIC_API_KEY))
    throw new Error("Claude를 쓰려면 Claude API 키를 넣어 주세요. (무료로 쓰려면 '내 PC의 무료 AI'를 고르세요)");
  if (/^[a-z0-9._:\/-]{1,80}$/i.test(s.localModel || "")) c.localModel = s.localModel;
  c.secrets = c.secrets || {};
  for (const k of SECRET_KEYS) {
    if (s.clear && s.clear.includes(k)) delete c.secrets[k];
    else if (s.secrets && s.secrets[k]) { const v = enc(s.secrets[k]); if (!v) throw new Error("이 PC에서 암호화 저장소를 사용할 수 없습니다"); c.secrets[k] = v; }
  }
  saveCfg(c);
  app.setLoginItemSettings({ openAtLogin: !!s.autostart, args: ["--hidden"] });
  quitting = true; stopServer(); quitting = false;
  await boot();
  return true;
});

// ---------------- 앱 수명주기 ----------------
if (!app.requestSingleInstanceLock()) app.quit();
app.on("second-instance", show);
app.setAppUserModelId("com.aura.assistant");

app.whenReady().then(() => {
  createWindow();
  if (!process.argv.includes("--hidden")) win.show();
  tray = new Tray(nativeImage.createFromPath(ICON).resize({ width: 16, height: 16 }));
  tray.setToolTip("AURA");
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: "AURA 열기", click: show },
    { label: "설정…", click: () => openSettings() },
    { label: "서버 다시 시작", click: async () => { quitting = true; stopServer(); quitting = false; await boot(); } },
    { label: "로그 폴더 열기", click: () => shell.openPath(userDir) },
    { type: "separator" },
    { label: "종료", click: () => { quitting = true; app.quit(); } },
  ]));
  tray.on("click", show);
  globalShortcut.register("CommandOrControl+Shift+Space", () => (win.isVisible() && win.isFocused() ? win.hide() : show()));
  boot();
  setupAutoUpdate();
});

// ---------------- 자동 업데이트 (GitHub Releases) ----------------
// 새 버전이 올라오면 백그라운드로 받아두고, 사용자가 확인하면 재시작하며 설치한다.
function setupAutoUpdate() {
  if (!app.isPackaged) return;
  let autoUpdater;
  try { ({ autoUpdater } = require("electron-updater")); } catch { return; }
  autoUpdater.autoDownload = true;
  autoUpdater.on("update-downloaded", async (info) => {
    const { response } = await dialog.showMessageBox({
      type: "info", buttons: ["나중에", "지금 재시작"], defaultId: 1, cancelId: 0,
      title: "AURA 업데이트", message: `새 버전 ${info.version} 준비 완료`, detail: "재시작하면 설치됩니다. (기억·설정은 그대로 유지)",
    });
    if (response === 1) { quitting = true; stopServer(); autoUpdater.quitAndInstall(); }
  });
  autoUpdater.on("error", () => {});
  const check = () => autoUpdater.checkForUpdates().catch(() => {});
  check();
  setInterval(check, 6 * 3600 * 1000);
}
app.on("before-quit", () => { quitting = true; stopServer(); });
app.on("will-quit", () => globalShortcut.unregisterAll());
app.on("window-all-closed", (e) => e.preventDefault());
