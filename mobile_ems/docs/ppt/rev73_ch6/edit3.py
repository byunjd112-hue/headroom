import sys, re, copy
from pptx import Presentation
A = "http://schemas.openxmlformats.org/drawingml/2006/main"; RN = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
prs = Presentation(sys.argv[1]); SL = list(prs.slides)
def ptext(p): return "".join((r.find(f"{{{A}}}t").text or "") for r in p.findall(f"{{{A}}}r"))
def setp(p, text):
    rs = p.findall(f"{{{A}}}r"); rs[0].find(f"{{{A}}}t").text = text
    for r in rs[1:]: p.remove(r)
SUB = [  # (찾을 글 전체, 바꿀 글)
 ("간선 1구간은 27m × 9가닥, 케이블만 약 717kg. 릴과 운반장비가 하중을 지지", "간선 1구간은 25m × 9가닥, 케이블만 약 664kg. 릴과 운반장비가 하중을 지지"),
 ("유효 25m + 양단 여장 각 1m =27m", "유효 23m + 양단 여장 각 1m = 25m"),
 ("27 ×2.95 =79.65kg", "25 × 2.95 = 73.75kg"), ("27 ×9 ×2.95 =716.85kg", "25 × 9 × 2.95 = 663.75kg"), ("8 ×716.85 =5,734.8kg", "8 × 663.75 = 5,310kg"),
 ("한 구간 9가닥(약 717kg)을 릴 카세트 하나로 묶어 대차에 옮겨 싣고 구간 위치까지 운반", "한 구간 9가닥(약 664kg)을 릴 카세트 하나로 묶어 대차에 옮겨 싣고 구간 위치까지 운반"),
 ("카세트 1개 약 0.9t(케이블 717kg + 틀과 커넥터 가정)", "카세트 1개 약 0.85t(케이블 664kg + 틀과 커넥터 가정)"),
 ("1,000kg 이상. 카세트 약 0.9t(케이블 717 + 틀 150 + 커넥터 36kg 가정)", "1,000kg 이상. 카세트 약 0.85t(케이블 664 + 틀 150 + 커넥터 36kg 가정)"),
 ("소형 릴 개수는 수량 증빙이 아님. 단면 여유가 폭 0.05m, 높이 0.09m 로 부족(다음 쪽). CAD 와 목업으로 확인.", "소형 릴 개수는 수량 증빙이 아님. 구간 25m 기준 단면 여유는 폭 0.11m, 높이 0.21m(다음 쪽). CAD 와 목업으로 확인."),
 ("※ 플랜지 외경과 바닥 프레임은 가정값. 여유가 폭 0.05m, 높이 0.09m 뿐이므로 환망 릴 지름 축소(권취 외경 0.95m 이하) 또는 분기 릴의 한쪽 줄 배치를 CAD 에서 먼저 검토.", "※ 플랜지 외경과 바닥 프레임은 가정값. 구간을 27m 에서 25m 로 줄여 권취 외경이 1.02m 에서 0.99m 로 작아짐. 폭 여유를 더 두려면 분기 릴의 한쪽 줄 배치를 CAD 에서 검토."),
 ("문서의 릴 치수를 컨테이너 내부 단면에 대입한 결과. 수납은 성립하나 여유 부족", "구간 25m 기준의 릴 치수를 컨테이너 내부 단면에 대입한 결과. 여유율은 폭 4.7%, 높이 8.8%"),
 ("Cu240mm² 단심, 27m/가닥. 총 72가닥 및 1,944m", "Cu240mm² 단심, 25m/가닥. 총 72가닥 및 1,800m"),
 ("※ 환망 27m 에는 양단 여유 포함. 전류 경로 216m 에서 전압 강하 약 3.69%. 한쪽 급전 595A 이하 관리와 분기 35m 이하 제한으로 보완(6-5C).", "※ 환망 25m 에는 양단 여유 2m 포함. 전류 경로 200m 에서 전압 강하 약 3.42% 로 간선 목표 3.5% 이내. 정격 630A 유지(6-5C)."),
 ("5,734.8 + 커넥터 144개 × 2kg", "5,310 + 커넥터 144개 × 2kg"), ("약 6,023kg", "약 5,598kg"), ("약 14,648kg / 여유 약 3,352kg", "약 14,223kg / 여유 약 3,777kg(21%)"),
 ("※ 릴 카세트 적재(약 0.9t)는 하강장치 정격 1.2t 이상의 하중 검증을 마친 뒤 적용. 운송 고정핀은 구동 전 승인 순서로 해제.", "※ 릴 카세트 적재(약 0.85t)는 하강장치 정격 1.2t 이상의 하중 검증을 마친 뒤 적용. 운송 고정핀은 구동 전 승인 순서로 해제."),
 ("한쪽 급전 595A 한도와 분기 35m 제한안(6-5C) 승인", "구간 25m, 전류 경로 200m 에서 630A 유지와 3.42%(6-5C) 승인"),
 ("0.65×(1.020²−0.640²)×0.100÷0.0383²", "0.65×(0.990²−0.640²)×0.100÷0.0383²"), ("27.95m≥ 27m", "25.28m ≥ 25m"),
 ("8뱅크×9가닥×27m=1944m /×2.95kg/m", "8뱅크 × 9가닥 × 25m = 1,800m / × 2.95kg/m"), ("5,734.80kg", "5,310.00kg"),
 ("기존 13.0V×216/200=14.04V /380V", "13.0V × 200 / 200 = 13.0V / 380V"), ("약 3.69%. 보완안은 6-5C", "약 3.42%. 목표 3.5% 이내(6-5C)"),
]
hit = {a: 0 for a, _ in SUB}; D = dict(SUB)
for sl in SL:
    for p in sl._element.iter(f"{{{A}}}p"):
        t = ptext(p)
        if t in D: setp(p, D[t]); hit[t] += 1
miss = [a for a, v in hit.items() if not v]; print("수정", sum(hit.values()), "곳, 못 찾음", len(miss)); [print("  못 찾음:", a[:60]) for a in miss]
def find(prefix):
    for sl in SL:
        for s in sl.shapes:
            if s.has_text_frame and s.text_frame.text.startswith(prefix): return sl
# 6-5C 다시 쓰기
sl = find("6-5C."); ph = [s for s in sl.shapes if s.name == "Text 3"]
setp(ph[3].text_frame._txBody.findall(f"{{{A}}}p")[0], "6-5C.  전압 강하 대응: 굵기와 구간 길이 재산정")
setp(ph[4].text_frame._txBody.findall(f"{{{A}}}p")[0], "정격 630A 를 유지하는 조건에서 굵기 증가와 구간 단축을 릴 크기, 카세트 무게, 컨테이너 여유까지 넣어 비교")
ROWS = [["방안", "전류 경로와 전압 강하", "릴과 컨테이너", "판정"],
 ["현행: 240mm² × 2, 구간 27m", "216m, 3.69%", "권취 외경 1.02m. 여유 폭 0.05m, 높이 0.09m. 카세트 케이블 717kg", "전압 초과, 여유 부족"],
 ["구간 단축: 240mm² × 2, 구간 25m", "200m, 3.42%", "권취 외경 0.99m. 여유 폭 0.11m, 높이 0.21m. 카세트 케이블 664kg", "적용. 630A 유지"],
 ["구간 추가 단축: 240mm² × 2, 구간 21m", "168m, 2.88%", "권취 외경 0.94m. 여유 폭 0.16m, 높이 0.31m. 카세트 케이블 558kg", "여유 우선 시 대안"],
 ["굵기 증가: 300mm² × 2, 구간 27m", "216m, 3.18%", "권취 외경 1.07m. 여유 폭 0.03m, 높이 0.05m. 카세트 케이블 약 900kg", "실장 곤란. 대차 1t 초과"],
 ["3병렬: 240mm² × 3, 구간 27m", "216m, 2.47%", "13가닥으로 뱅크 폭 증가, 4열 배치 불가. 카세트 케이블 1,035kg", "실장 불가"]]
tb = [s for s in sl.shapes if s.has_table][0]; tbl = tb.table._tbl; grid = tbl.find(f"{{{A}}}tblGrid"); cols = grid.findall(f"{{{A}}}gridCol")
if len(cols) == 3:
    tot = sum(int(c.get("w")) for c in cols); ws = [0.24, 0.16, 0.40, 0.20]; n = copy.deepcopy(cols[-1]); grid.append(n)
    for c, w in zip(grid.findall(f"{{{A}}}gridCol"), ws): c.set("w", str(int(tot * w)))
    for tr in tbl.findall(f"{{{A}}}tr"): tr.append(copy.deepcopy(tr.findall(f"{{{A}}}tc")[-1]))
trs = tbl.findall(f"{{{A}}}tr")
while len(trs) > len(ROWS): tbl.remove(trs.pop())
for tr, row in zip(trs, ROWS):
    tr.set("h", str(int(0.66 * 914400))) if tr is not trs[0] else None
    for tc, v in zip(tr.findall(f"{{{A}}}tc"), row):
        ps = tc.find(f"{{{A}}}txBody").findall(f"{{{A}}}p"); setp(ps[0], v)
foot = [s for s in sl.shapes if s.name == "주석"][0]
setp(foot.text_frame._txBody.findall(f"{{{A}}}p")[0], "※ 굵기를 늘리면 전압 강하는 줄지만 릴 지름과 무게가 늘어 2호 단면과 대차 한도를 넘음. 구간 25m 적용 시 유효 둘레 184m, 최대 전개 반경 약 99m(27m 일 때 약 104m). 300mm² 는 약 3.7kg/m, 바깥지름 약 42mm 가정.")
# 단면 그림 교체
sl = find("6-4D-1."); pc = [s for s in sl.shapes if s.shape_type == 13][0]; _, rid = sl.part.get_or_add_image_part("sec2.png"); pc._element.xpath(".//a:blip")[0].set(f"{{{RN}}}embed", rid)
prs.save(sys.argv[2]); print("저장")
