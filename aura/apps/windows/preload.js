// 웹 화면에 꼭 필요한 기능만 노출한다 (파일·셸 접근 없음).
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("auraNative", {
  platform: "windows",
  getToken: () => ipcRenderer.invoke("aura:token"),
  notify: (title, body) => ipcRenderer.send("aura:notify", title, body),
  openExternal: (url) => ipcRenderer.send("aura:open", url),
  openSettings: () => ipcRenderer.send("aura:settings"),
});
