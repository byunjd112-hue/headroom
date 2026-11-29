const { chromium } = require("playwright"); const path = require("path"), fs = require("fs");
const FD = "/home/user/headroom/mobile_ems/docs/ppt/fonts";
const FT = f => "data:font/woff2;base64," + fs.readFileSync(path.join(FD, f)).toString("base64");
const css = [400, 700].map(w => `@font-face{font-family:NSK;font-weight:${w};src:url(${FT(`noto-sans-kr-korean-${w}-normal.woff2`)})}@font-face{font-family:NSK;font-weight:${w};src:url(${FT(`noto-sans-kr-latin-${w}-normal.woff2`)});unicode-range:U+0000-00FF}`).join("");
const B64 = f => "data:image/png;base64," + fs.readFileSync(f).toString("base64");
const mark = (x, y, n) => `<circle cx="${x}" cy="${y}" r="25" fill="#e8402a" stroke="#fff" stroke-width="4.5"/><text x="${x}" y="${y + 10}" font-size="28" font-weight="700" fill="#fff" text-anchor="middle">${n}</text>`;
const T = (x, y, t, o = {}) => `<text x="${x}" y="${y}" font-size="${o.s || 26}" font-weight="700" fill="${o.c || "#fff"}" text-anchor="${o.a || "middle"}" paint-order="stroke" stroke="#000a" stroke-width="5">${t}</text>`;
const dimH = (x1, x2, y, t, c = "#ffd84d") => `<path d="M${x1} ${y}H${x2}M${x1} ${y - 12}V${y + 12}M${x2} ${y - 12}V${y + 12}" stroke="${c}" stroke-width="4.5" fill="none"/>` + T((x1 + x2) / 2, y - 14, t, { c });
const dimV = (x, y1, y2, t, c) => `<path d="M${x} ${y1}V${y2}M${x - 12} ${y1}H${x + 12}M${x - 12} ${y2}H${x + 12}" stroke="${c}" stroke-width="4.5" fill="none"/>` + T(x + 14, (y1 + y2) / 2 + 9, t, { c, a: "start" });
const img = f => `<image href="${B64(f)}" width="1344" height="752"/>`;
const M1 = [[113, 300, 1], [226, 300, 2], [226, 470, 3], [466, 330, 4], [700, 330, 5], [790, 300, 6], [985, 300, 7], [1215, 330, 8]];
const M2 = [[93, 330, 1], [250, 300, 2], [250, 560, 3], [660, 410, 4], [680, 215, 5], [1130, 520, 6], [1262, 330, 7]];
const pages = {
  "mk1.png": [1344, 752, img("t_in1.png") + M1.map(m => mark(...m)).join("")],
  "mk2.png": [1344, 752, img("m_cut2.png") + M2.map(m => mark(...m)).join("")],
  "dim2.png": [1344, 752, img("m_cut2.png") + dimH(150, 1283, 118, "내부 길이 5.90 m") + dimH(165, 350, 640, "전방 1.10 m", "#6FB6FF") + dimH(360, 975, 640, "카세트 0.85 m × 4 = 3.40 m", "#7CFF4D") + dimH(983, 1283, 640, "후방 1.30 m", "#6FB6FF") + dimV(1000, 258, 603, "2층 1.80 m", "#7CFF4D") + dimV(1000, 160, 250, "여유 0.59 m", "#ff6b5a") + T(668, 236, "호이스트 주행 공간", { c: "#ff6b5a" })],
};
// 평면 배치 그림
(() => { const W = 1056, H = 250, D = "#1b2733"; const TT = (x, y, t, o = {}) => `<text x="${x}" y="${y}" font-size="${o.s || 17}" font-weight="${o.b ? 700 : 400}" fill="${o.c || D}" text-anchor="${o.a || "middle"}">${t}</text>`;
  const ph = 238, pw = 300; let g = `<svg x="6" y="6" width="${pw}" height="${ph}" viewBox="250 60 870 690" preserveAspectRatio="xMidYMid slice"><image href="${B64("t_store.png")}" width="1344" height="752"/></svg><rect x="6" y="6" width="${pw}" height="${ph}" fill="none" stroke="#7a6a52" stroke-width="2"/>`;
  const x0 = pw + 40, sc = 112, y0 = 34, h0 = 2.35 * sc * 0.62, L = m => x0 + m * sc, R = (x, y, w, h, f) => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${f}" stroke="#55626f" stroke-width="1.5"/>`;
  g += TT(x0, 22, "위에서 본 평면 배치. 위쪽이 B면, 아래쪽이 A면", { a: "start", b: 1, s: 16, c: "#5b4a34" });
  g += `<rect x="${x0}" y="${y0}" width="${5.9 * sc}" height="${h0}" fill="#fff" stroke="${D}" stroke-width="2.5"/>`;
  g += R(L(0), y0, 1.1 * sc, h0 * 1.10 / 2.35, "#dbe9f7") + TT(L(0.55), y0 + h0 * 0.28, "수납", { b: 1 }) + R(L(0), y0 + h0 * 1.15 / 2.35, 1.1 * sc, h0 * 1.20 / 2.35, "#ffe9a8") + TT(L(0.55), y0 + h0 * 0.80, "분기 릴", { b: 1 });
  for (let c = 0; c < 4; c++) g += R(L(1.1 + c * 0.85) + 2, y0 + 5, 0.85 * sc - 4, h0 - 10, "#e3e6ea") + TT(L(1.1 + c * 0.85 + 0.425), y0 + h0 / 2 + 6, ["4, 8", "3, 7", "2, 6", "1, 5"][c], { s: 16 });
  g += R(L(4.55), y0 + 9, 1.25 * sc, h0 - 18, "#cfe3c5") + TT(L(5.175), y0 + h0 / 2 + 6, "대차", { b: 1 });
  g += `<path d="M${L(5.9)} ${y0 + 3}V${y0 + h0 - 3}M${L(0.2)} ${y0}H${L(0.9)}M${L(0.2)} ${y0 + h0}H${L(0.9)}" stroke="#e8402a" stroke-width="6"/>`;
  g += TT(L(0), y0 + h0 + 24, "점검문 2곳", { a: "start", c: "#e8402a", b: 1, s: 16 }) + TT(L(2.8), y0 + h0 + 24, "릴 카세트 4줄 × 2층", { s: 16 }) + TT(L(5.9), y0 + h0 + 24, "후방 문", { a: "end", c: "#e8402a", b: 1, s: 16 });
  pages["plan.png"] = [W, H, g]; })();
(async () => { const b = await chromium.launch();
  for (const [f, [W, H, g]] of Object.entries(pages)) { const p = await b.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: f === "plan.png" ? 2 : 1.6 });
    await p.setContent(`<style>${css} body{margin:0;background:#fff} text{font-family:NSK}</style><svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${g}</svg>`); await p.evaluate(() => document.fonts.ready); await p.screenshot({ path: f }); await p.close(); }
  await b.close(); })();
