const { chromium } = require("playwright"); const path = require("path"), fs = require("fs");
const FD = "/home/user/headroom/mobile_ems/docs/ppt/fonts";
const FT = f => "data:font/woff2;base64," + fs.readFileSync(path.join(FD, f)).toString("base64");
const css = [400, 700].map(w => `@font-face{font-family:NSK;font-weight:${w};src:url(${FT(`noto-sans-kr-korean-${w}-normal.woff2`)})}@font-face{font-family:NSK;font-weight:${w};src:url(${FT(`noto-sans-kr-latin-${w}-normal.woff2`)});unicode-range:U+0000-00FF}`).join("");
const W = 1188, H = 664, K = 200;   // 1 m = 200 px
const T = (x, y, t, o = {}) => `<text x="${x}" y="${y}" font-size="${o.s || 15}" font-weight="${o.b ? 700 : 400}" fill="${o.c || "#1b2733"}" text-anchor="${o.a || "middle"}">${t}</text>`;
const R = (x, y, w, h, f, st = "#1b2733", sw = 1.5, ex = "") => `<rect x="${x}" y="${y}" width="${w}" height="${h}" fill="${f}" stroke="${st}" stroke-width="${sw}" ${ex}/>`;
const LN = (a, b, c, d, st = "#1b2733", sw = 1.5, ex = "") => `<line x1="${a}" y1="${b}" x2="${c}" y2="${d}" stroke="${st}" stroke-width="${sw}" ${ex}/>`;
const C = (x, y, r, f, st = "#1b2733", sw = 2) => `<circle cx="${x}" cy="${y}" r="${r}" fill="${f}" stroke="${st}" stroke-width="${sw}"/>`;
let g = ""; const OD = "#56653a", LV = "#1f3a5f", RED = "#b3261e", GR = "#55626f";
g += T(W / 2, 34, "2호 컨테이너 단면 치수 검토(뒤에서 본 모습, 치수 비율 그림)", { s: 21, b: 1 }) + T(W / 2, 58, "문서의 릴 치수(구간 25 m 기준 환망 릴 권취 외경 0.99 m, 분기 릴 0.54 m)를 20ft 컨테이너 내부 2.35 × 2.39 m 에 대입", { s: 13.5, c: "#8a4b12" });
const cx = 400, top = 122, iw = 2.35 * K, ih = 2.39 * K, x0 = cx - iw / 2, fl = top + ih;
g += R(x0 - 9, top - 9, iw + 18, ih + 18, "#f4f8ec", OD, 5) + R(x0, top, iw, ih, "#fbfcf7", OD, 1);
const fr = 0.52 * K, base = 0.10 * K;            // 환망 릴 플랜지 반지름 0.55 m(외경 1.10), 바닥 프레임 0.10
[0, 1].forEach(t => { const cy = fl - base - fr - t * 2 * fr; g += C(cx, cy, fr, "#c9d1d9") + C(cx, cy, 0.495 * K, "#20242a") + C(cx, cy, 0.32 * K, "#e8ecef") + T(cx, cy + 5, t ? "환망 뱅크 상단" : "환망 뱅크 하단", { s: 13, b: 1 }); });
g += R(x0, fl - base, iw, base, "#8d9661", OD, 1) + T(cx, fl - base + 15, "바닥 프레임 0.10 m", { s: 11, c: "#fff" });
const mr = 0.30 * K; [-1, 1].forEach(d => { const mx = cx + d * (iw / 2 - mr - 2), my = fl - base - mr; g += C(mx, my, mr, "#c9d1d9") + C(mx, my, 0.27 * K, "#20242a") + C(mx, my, 0.175 * K, "#e8ecef") + T(mx, my + 4, "분기", { s: 11, b: 1 });
  g += `<path d="M${cx + d * fr * 0.7} ${fl - base - 2 * fr - fr * 0.7} Q${cx + d * (iw / 2 - 30)} ${fl - base - 2 * mr - 60} ${cx + d * (iw / 2 + 9)} ${fl - base - 2 * mr - 30}" fill="none" stroke="${LV}" stroke-width="4" stroke-dasharray="7 5"/>` + T(cx + d * (iw / 2 + 62), fl - base - 2 * mr - 40, d < 0 ? "A면 출구" : "B면 출구", { s: 13, b: 1, c: LV }); });
// 치수선
g += LN(x0, top - 26, x0 + iw, top - 26, GR, 1) + LN(x0, top - 32, x0, top - 20, GR, 1) + LN(x0 + iw, top - 32, x0 + iw, top - 20, GR, 1) + T(cx, top - 31, "내부 폭 2.35 m", { s: 12.5, c: GR });
g += LN(x0 - 30, top, x0 - 30, fl, GR, 1) + LN(x0 - 36, top, x0 - 24, top, GR, 1) + LN(x0 - 36, fl, x0 - 24, fl, GR, 1) + `<text x="${x0 - 38}" y="${(top + fl) / 2}" font-size="12.5" fill="${GR}" text-anchor="middle" transform="rotate(-90 ${x0 - 38} ${(top + fl) / 2})">내부 높이 2.39 m</text>`;
g += T(cx + fr * 0.75, top + 24, "상단 여유 0.21 m", { s: 12, b: 1, c: RED, a: "start" });
g += LN(cx + fr, fl - base - 2 * mr - 8, cx + fr + 5, fl - base - 2 * mr - 8, RED, 3) + T(cx, fl - base - 2 * fr + 4, "", {});
g += T(cx + fr + 4, fl - base - 2 * mr - 14, "틈 0.055 m", { s: 11.5, b: 1, c: RED, a: "start" });
// 오른쪽 표
const px = 760, pw = 400; let y = 122;
const row = (a, b, c, col) => { g += R(px, y, pw, 30, "#fff", "#c9d1d9", 0.8) + T(px + 10, y + 20, a, { s: 13, a: "start", b: 1 }) + T(px + 150, y + 20, b, { s: 13, a: "start" }) + T(px + pw - 10, y + 20, c, { s: 13, a: "end", b: 1, c: col || "#1b2733" }); y += 30; };
g += R(px, y, pw, 30, LV, LV) + T(px + 10, y + 20, "폭 방향 수지", { s: 14, b: 1, a: "start", c: "#fff" }); y += 30;
row("환망 릴", "플랜지 외경 1.04 m", "1.04 m"); row("분기 릴 2줄", "플랜지 외경 0.60 m × 2", "1.20 m"); row("합계", "1.04 + 1.20", "2.24 m"); row("여유", "2.35 에서 2.24 를 뺌", "0.11 m", RED);
y += 14; g += R(px, y, pw, 30, LV, LV) + T(px + 10, y + 20, "높이 방향 수지", { s: 14, b: 1, a: "start", c: "#fff" }); y += 30;
row("환망 릴 2단", "1.04 m × 2", "2.08 m"); row("바닥 프레임", "가정", "0.10 m"); row("합계", "2.08 + 0.10", "2.18 m"); row("여유", "2.39 에서 2.18 을 뺌", "0.21 m", RED);
y += 14; g += R(px, y, pw, 96, "#fff7e6", "#c98a1a", 1.2) + T(px + 12, y + 22, "판정", { s: 14, b: 1, a: "start", c: "#8a4b12" }) + T(px + 12, y + 44, "구간 25 m 적용 시 여유는 폭 0.11 m, 높이 0.21 m", { s: 12.5, a: "start" }) + T(px + 12, y + 64, "여유율은 폭 4.7 %, 높이 8.8 %. 구간 27 m 일 때는 0.05, 0.09 m", { s: 12.5, a: "start" }) + T(px + 12, y + 84, "폭 여유를 더 두려면 분기 릴을 한쪽 줄로 배치", { s: 12.5, a: "start", b: 1, c: RED });
g += T(cx, H - 14, "플랜지 외경은 권취 외경에 0.05 m 를 더한 가정값. 점선은 상단 뱅크의 A면과 B면 출구 경로", { s: 12, c: GR });
(async () => { const b = await chromium.launch(), p = await b.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 2 });
  await p.setContent(`<style>${css} body{margin:0;background:#fff} text{font-family:NSK}</style><svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${g}</svg>`); await p.evaluate(() => document.fonts.ready); await p.screenshot({ path: "sec2.png" }); await b.close(); })();
