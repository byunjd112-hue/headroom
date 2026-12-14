// 미국 군 마이크로그리드 사업 참여 검토(내부 검토 메모). 사용자가 준 Word 원본(2026. 12. 15.)을 공통 Word 양식(lib.js)으로 다시 엮은 것.
//   NODE_PATH=/opt/node-tools/node_modules node docs/memo/build_usace_memo.js <출력.docx>
// 원본의 사실(공고 내용, 수치)은 그대로 두고, '시사점'은 원본의 사실에서 이끈 검토 의견으로 쓴다(새 사실을 지어내지 않는다).
// 발표 자료(PDF)의 본문은 아직 읽지 못했다(SAM.gov 접속 필요) — 읽으면 PRES 에 넣는다.
const { ExternalHyperlink, TextRun, Paragraph, AlignmentType } = require("docx");
const L = require("../lib.js"), { P, H1, NOTE, CAP, TBL, KV, run, save, S } = L;
const out = process.argv[2] || "미국군_마이크로그리드_사업참여검토.docx";
const URL = "https://sam.gov/opp/04a96c700f4f4ee3b8a7333295f5e672/view#attachments-links";
const PRES = null;      // 발표 자료 본문 요약: [[구분, 내용], …]. null 이면 '미확인'으로 적는다

const body = [];
body.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { before: 0, after: 120 }, children: [run("미국 군 마이크로그리드 사업 참여 검토", { size: S.title, bold: true })] }));
body.push(new Paragraph({ alignment: AlignmentType.CENTER, spacing: { after: 200 }, children: [run("내부 검토용", { size: S.note, color: "595959" })] }));
body.push(TBL(["항목", "내용"], [
  ["문서 구분", "내부 검토용"],
  ["작성 기준일", "2026. 12. 15. (KST)"],
  ["발주 기관", "USACE Louisville 지역"],
  ["대상 사업", "Columbus 마이크로그리드, McAlester 마이크로그리드"],
  ["근거", "SAM.gov 12/14 개정 공고 및 발표 자료 첨부"]], [22, 78], { bold: [0] }));

body.push(H1("1. 검토 의견"));
body.push(P("Columbus 사업을 우선 검토함. 초기 견적보다 미국 설계·시공 주계약 후보의 자격과 한화의 참여 범위(ESS 공급·통합제어)를 먼저 확인할 필요가 있음."));

body.push(H1("2. 사업별 적합성"));
body.push(CAP("표 1  사업별 적합성", true));
body.push(TBL(["사업", "공고 범위", "판단"], [
  ["Columbus", "기존 공고가 ESS를 포함한 복수 대안을 검토 대상으로 제시함", "한화의 ESS·통합제어 실적을 제시할 여지가 상대적으로 큼. 우선 검토"],
  ["McAlester", "합동 설명회와 별개로 발주하는 사업임. 공고 범위에 ESS가 명시되지 않음", "ESS 공급 기회로 전제하기 어려움"]], [16, 44, 40], { bold: [0] }));

body.push(H1("3. 공고에서 확인한 참여 요건"));
body.push(CAP("표 2  참여 요건", true));
body.push(TBL(["구분", "확인 내용"], [
  ["제출 일정 및 방식", "정식 RFQ 공개 후 14일(달력일) 이내 제출 예고. 1차는 자격·실적 심사이며 가격 제출 금지. 최대 3개 후보를 추려 2차 발표와 개략견적을 받는 구조"],
  ["보증", "단일사업 보증능력 Columbus 5,200만 달러, McAlester 5,400만 달러. 총 보증능력은 두 사업 각각 1억 달러"],
  ["보안", "두 사업 모두 입찰자에 CMMC Level 2 요구 예고. 하도급사 적용 범위와 증빙 시점은 정식 RFQ에서 확인 필요"],
  ["계약 단계", "2027년 2월은 초기 설계·사전시공 단계의 계약 목표. 공사 상한가격(GMP)은 이후 협상"],
  ["금액", "사업별 5,000만~7,500만 달러는 공사비 추정치임. 확정 계약액 또는 ESS 발주액이 아님"]], [20, 80], { bold: [0] }));
body.push(H1("4. 발표 자료 내용 및 검토 범위"));
if (PRES) { body.push(CAP("표 3  발표 자료 요약", true)); body.push(TBL(["구분", "내용"], PRES, [20, 80], { bold: [0] })); }
else body.push(P("SAM.gov 개정 공고에 발표 자료(PDF)가 게시된 것만 확인함. 슬라이드 본문은 미확인 상태이며 확인 후 이 절에 요약을 반영할 것."));

body.push(new Paragraph({ spacing: { after: 100, line: 280 }, children: [run("근거: ", { size: S.note, color: "595959" }),
  new ExternalHyperlink({ link: URL, children: [new TextRun({ text: "SAM.gov 12/14 개정 공고 및 발표 자료 첨부", font: "맑은 고딕", size: S.note, color: "005C99", underline: {} })] })] }));
body.push(NOTE(PRES ? "검토 범위: 개정 공고 본문 및 발표 자료. 정식 RFQ는 미공개." : "검토 범위: 개정 공고 본문. 발표 자료(PDF)는 게시만 확인했으며 슬라이드 본문과 정식 RFQ는 미확인."));


body.push(H1("5. 시사점"));
body.push(P("아래는 공고에서 확인한 사실에서 이끈 검토 의견임. 정식 RFQ 공개 후 다시 확인할 것."));
body.push(CAP(PRES ? "표 4  시사점" : "표 3  시사점", true));
body.push(TBL(["구분", "근거", "시사점"], [
  ["참여 구조", "단일사업 보증능력 5,200만~5,400만 달러, 총 1억 달러, 입찰자 CMMC Level 2", "한화 단독 입찰보다 보증과 인증을 갖춘 미국 설계·시공 주계약사의 팀원으로 ESS 공급·통합제어를 맡는 구조가 현실적임"],
  ["평가 방식", "1차는 자격·실적 심사, 가격 제출 금지", "1차 경쟁력은 가격이 아니라 영문 유사 실적과 팀별 역할의 명확성에 달려 있음"],
  ["준비 기간", "정식 RFQ 공개 후 14일 이내 제출", "RFQ 공개 전에 주계약 후보 선정, 실적 자료 및 역할표를 미리 갖추지 않으면 기한 내 제출이 어려움"],
  ["사업 시점", "2027년 2월 초기 설계·사전시공 단계 계약, GMP는 이후 협상", "ESS 규모와 사양이 설계 단계에서 정해지므로 초기 단계부터 팀에 들어가야 사양 반영에 유리함"],
  ["사업 규모", "5,000만~7,500만 달러는 공사비 추정치이며 ESS 발주액이 아님", "한화 몫(ESS·통합제어)의 금액은 따로 산정하여 사업성을 판단할 것"],
  ["보안 인증", "하도급사의 CMMC 적용 범위와 증빙 시점 미확인", "하도급사에도 적용되면 인증 준비 기간이 참여 일정의 제약이 될 수 있으므로 사전 확인 필요"],
  ["사업 선택", "Columbus는 ESS를 포함한 대안 제시, McAlester는 ESS 미명시", "검토 역량을 Columbus에 우선 배분하고 McAlester는 정식 RFQ의 범위 확인 후 판단함"]], [14, 38, 48], { bold: [0] }));

body.push(H1("6. 우선 준비사항"));
body.push(CAP(PRES ? "표 5  우선 준비사항" : "표 4  우선 준비사항", true));
body.push(TBL(["순서", "조치"], [
  ["1", "미국 주계약 후보의 보증능력 및 CMMC 확인"],
  ["2", "한화 수행 범위 구분(ESS 공급, 통합제어)"],
  ["3", "영문 유사 실적 1장과 팀별 역할표 준비"],
  ["4", "정식 RFQ에서 참여 요건 확정"]], [12, 88], { bold: [0] }));

save(body, out, "미국 군 마이크로그리드 사업 참여 검토");
