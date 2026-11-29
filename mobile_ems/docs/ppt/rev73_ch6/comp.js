const { chromium } = require("playwright"); const path = require("path"), fs = require("fs");
const FD = "/home/user/headroom/mobile_ems/docs/ppt/fonts";
const FT = f => "data:font/woff2;base64," + fs.readFileSync(path.join(FD, f)).toString("base64");
const css = [400, 700].map(w => `@font-face{font-family:NSK;font-weight:${w};src:url(${FT(`noto-sans-kr-korean-${w}-normal.woff2`)})}@font-face{font-family:NSK;font-weight:${w};src:url(${FT(`noto-sans-kr-latin-${w}-normal.woff2`)});unicode-range:U+0000-00FF}`).join("");
const B64 = f => "data:image/png;base64," + fs.readFileSync(f).toString("base64");
const W = 1188, H = 453, IW = 716, IH = IW * 752 / 1344, k = IW / 1344, IY = 6, D = "#1b2733", NV = "#1f3a5f";
const TT = (x, y, t, o = {}) => `<text x="${x}" y="${y}" font-size="${o.s || 13}" font-weight="${o.b ? 700 : 400}" fill="${o.c || D}" text-anchor="${o.a || "start"}">${t}</text>`;
const mark = (x, y, n) => `<circle cx="${x * k}" cy="${IY + y * k}" r="13" fill="#e8402a" stroke="#fff" stroke-width="2.5"/><text x="${x * k}" y="${IY + y * k + 5}" font-size="14" font-weight="700" fill="#fff" text-anchor="middle">${n}</text>`;
function page(o) {
  let g = `<image href="${B64(o.img)}" x="0" y="${IY}" width="${IW}" height="${IH}"/>`;
  o.marks.forEach(m => g += mark(m[0], m[1], m[2]));
  const px = IW + 16, pw = W - px - 6; let y = IY;
  g += `<rect x="${px}" y="${y}" width="${pw}" height="28" fill="${NV}"/>` + TT(px + 10, y + 19, o.head, { s: 13.5, b: 1, c: "#fff" }); y += 28;
  o.rows.forEach((r, i) => { const h = r[2] ? 41 : 25; g += `<rect x="${px}" y="${y}" width="${pw}" height="${h}" fill="${i % 2 ? "#f5f7fa" : "#fff"}" stroke="#c9d1d9" stroke-width="0.8"/><circle cx="${px + 18}" cy="${y + h / 2}" r="11" fill="#e8402a"/><text x="${px + 18}" y="${y + h / 2 + 4.5}" font-size="12.5" font-weight="700" fill="#fff" text-anchor="middle">${i + 1}</text>` + TT(px + 38, y + 17, r[0], { b: 1 }) + TT(px + 38 + o.c1, y + 17, r[1], { s: 12.5 }) + (r[2] ? TT(px + 38 + o.c1, y + 34, r[2], { s: 12.5 }) : ""); y += h; });
  g += TT(IW / 2, IY + IH + 18, (o.plan ? "A면에서 본 절단면 실사 개념도(AI 생성). 수납은 반대쪽 B면. 릴 개수와 비율은 개념 표현" : "절단면 실사 개념도(AI 생성). 릴 개수와 비율은 개념 표현"), { s: 11.5, c: "#55626f", a: "middle" });
  y += 8; const bh = H - y - 6;
  g += `<rect x="${px}" y="${y}" width="${pw}" height="${bh}" fill="#fff7e6" stroke="#c98a1a" stroke-width="1.2"/>`;
  if (o.plan) {
    const ih = bh - 16, iw = ih * 0.9; g += `<svg x="${px + 8}" y="${y + 8}" width="${iw}" height="${ih}" viewBox="330 0 677 752" preserveAspectRatio="xMidYMid slice"><image href="${B64(o.inset)}" width="1344" height="752"/></svg>`;
    const x0 = px + 8 + iw + 12, w0 = px + pw - 10 - x0, sc = Math.min(w0 / 5.9, (bh - 62) / 2.35), y0 = y + 34, h0 = 2.35 * sc, L = (m) => x0 + m * sc, R = (x, yy, w, h, f, st) => `<rect x="${x}" y="${yy}" width="${w}" height="${h}" fill="${f}" stroke="${st || "#55626f"}" stroke-width="1"/>`;
    g += TT(x0, y + 20, "평면 배치(위에서 본 모습. 위쪽이 B면)", { s: 12.5, b: 1, c: "#8a4b12" });
    g += R(x0, y0, 5.9 * sc, h0, "#fff", "#1b2733");
    g += R(L(0), y0, 1.1 * sc, 1.10 / 2.35 * h0, "#dbe9f7") + TT(L(0.55), y0 + 0.62 / 2.35 * h0, "수납", { s: 10.5, b: 1, a: "middle" });
    g += R(L(0), y0 + 1.15 / 2.35 * h0, 1.1 * sc, 1.20 / 2.35 * h0, "#ffe9a8") + TT(L(0.55), y0 + 1.85 / 2.35 * h0, "분기 릴", { s: 10.5, b: 1, a: "middle" });
    for (let c = 0; c < 4; c++) g += R(L(1.1 + c * 0.85) + 1, y0 + 3, 0.85 * sc - 2, h0 - 6, "#e3e6ea") + TT(L(1.1 + c * 0.85 + 0.425), y0 + h0 / 2 + 4, ["4, 8", "3, 7", "2, 6", "1, 5"][c], { s: 10, a: "middle" });
    g += R(L(4.55), y0 + 5, 1.25 * sc, h0 - 10, "#cfe3c5") + TT(L(5.175), y0 + h0 / 2 + 4, "대차", { s: 10.5, b: 1, a: "middle" });
    g += `<line x1="${L(5.9)}" y1="${y0 + 2}" x2="${L(5.9)}" y2="${y0 + h0 - 2}" stroke="#e8402a" stroke-width="4"/>` + TT(L(5.9), y0 + h0 + 14, "후방 문", { s: 10.5, a: "end", c: "#e8402a", b: 1 });
    g += `<line x1="${L(0.2)}" y1="${y0}" x2="${L(0.9)}" y2="${y0}" stroke="#e8402a" stroke-width="4"/><line x1="${L(0.2)}" y1="${y0 + h0}" x2="${L(0.9)}" y2="${y0 + h0}" stroke="#e8402a" stroke-width="4"/>` + TT(L(0), y0 + h0 + 14, "점검문 2곳", { s: 10.5, c: "#e8402a", b: 1 });
    g += TT(L(1.1 + 1.7), y0 + h0 + 14, "릴 카세트", { s: 10.5, a: "middle" });
    return g;
  }
  let tx = px + 12;
  if (o.inset) { const ih = bh - 16, iw = ih * 1.5; g += `<svg x="${px + 8}" y="${y + 8}" width="${iw}" height="${ih}" viewBox="150 0 1128 752" preserveAspectRatio="xMidYMid slice"><image href="${B64(o.inset)}" width="1344" height="752"/></svg>`; tx = px + 8 + iw + 10; }
  g += TT(tx, y + 22, o.box[0], { s: 13.5, b: 1, c: "#8a4b12" });
  o.box.slice(1).forEach((t, i) => g += TT(tx, y + 42 + i * 18, t, { s: 12 }));
  return g;
}
const P1 = { img: "t_in1.png", out: "comp1.png", head: "1호 컨테이너: 수전 및 전원 인입", c1: 96,
  marks: [[113, 300, 1], [226, 300, 2], [226, 470, 3], [466, 330, 4], [700, 330, 5], [790, 300, 6], [985, 300, 7], [1215, 330, 8]],
  rows: [["제어반", "릴 조작, 비상정지, 상태 표시"], ["건조함", "22.9kV 보호구, 검전기, 절연봉,", "접지기구. 위 칸은 완충 계측함(시험기)"], ["중량 서랍", "절연 공구, 토크렌치, 단말 전용공구,", "예비 부품과 소모품(상한 650kg)"], ["수전 릴 1", "22.9kV 수전 케이블(빨강). 고정 전동 릴"], ["수전 릴 2", "22.9kV 수전 케이블(검정). 고정 전동 릴"], ["고압 칸막이", "특고압 구획과 저압 구획 분리"], ["인입선 릴", "전원차량 7대용 30m 인입선.", "전원 종류와 차량 번호별 고정 전동 릴"], ["후방 수납", "케이블 보호대, 롤러 받침, 접지봉, 표지.", "추가 케이블 전용랙(상한 1,200kg)"]],
  box: ["풀고 감는 방법과 수납", "릴은 모두 고정. 긴 측면을 열고 전동으로 풀고 감음.", "추가 수납 합계 2,800kg 은 예산 상한(6-16B).", "소화기와 구급함은 문 옆 바깥쪽에 배치."] };
const P2 = { img: "m_cut2.png", out: "comp2.png", head: "2호 컨테이너: 환망 및 부하 배전", c1: 96, inset: "t_store.png", iw: 236, plan: 1,
  marks: [[93, 330, 1], [250, 300, 2], [250, 560, 3], [660, 410, 4], [680, 215, 5], [1130, 520, 6], [1262, 330, 7]],
  rows: [["제어반", "호이스트 전원, 조명, 상태 표시"], ["분기 릴 선반", "A면 쪽 폭 1.20m. 휴대 릴 36개(1인 운반).", "선반 4단 × 축 2줄 × 5개 = 40자리"], ["전방 수납", "B면 쪽 폭 1.10m. 건조함, 계측함, 중량 서랍.", "B면 점검문으로 접근. 약 400kg(가정)"], ["릴 카세트", "환망 간선. 카세트 8개(2층 × 4줄),", "카세트마다 릴 9개. 번호 순서로 반출"], ["호이스트", "천장 주행 레일과 수평 걸이대.", "신축 레일로 문 밖 약 1m 까지"], ["대차 보관", "대차(AGV) 1대. 체인 4점 고정.", "경사판, 펜던트, 예비 솔 함께 보관"], ["후방 문", "카세트와 대차가 나오는 유일한 출구"]],
  box: ["풀고 감는 방법과 수납", "카세트는 후방 문으로 내려", "대차가 현장에서 포설과 회수.", "분기 릴은 사람이 들고 가서 포설.", "전방 수납은 측면 점검문으로", "접근(왼쪽 사진)."] };
(async () => { const b = await chromium.launch();
  for (const o of [P1, P2]) { const p = await b.newPage({ viewport: { width: W, height: H }, deviceScaleFactor: 2 });
    await p.setContent(`<style>${css} body{margin:0;background:#fff} text{font-family:NSK}</style><svg xmlns="http://www.w3.org/2000/svg" width="${W}" height="${H}" viewBox="0 0 ${W} ${H}">${page(o)}</svg>`); await p.evaluate(() => document.fonts.ready); await p.screenshot({ path: o.out }); }
  await b.close(); })();
