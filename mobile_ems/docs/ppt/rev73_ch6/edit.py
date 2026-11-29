import copy, re, sys
from pptx import Presentation
from pptx.opc.constants import RELATIONSHIP_TYPE as RT
from pptx.util import Inches
from lxml import etree
A = "http://schemas.openxmlformats.org/drawingml/2006/main"; RN = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
prs = Presentation("in.pptx"); SL = list(prs.slides); T_TAB, T_PIC = SL[47], SL[49]          # 표만 있는 쪽, 그림 + 표 쪽
ID = {i + 1: s.slide_id for i, s in enumerate(SL)}

def dup(src):
    new = prs.slides.add_slide(src.slide_layout); tree = new.shapes._spTree
    for el in list(tree):
        if not el.tag.endswith("}nvGrpSpPr") and not el.tag.endswith("}grpSpPr"): tree.remove(el)
    for el in src.shapes._spTree:
        if not el.tag.endswith("}nvGrpSpPr") and not el.tag.endswith("}grpSpPr"): tree.append(copy.deepcopy(el))
    return new
def settext(tf_el, text):
    """글상자 · 칸의 첫 문단 첫 런의 서식을 유지하고 글만 바꾼다"""
    ps = tf_el.findall(f"{{{A}}}p"); p0 = ps[0]
    for p in ps[1:]: tf_el.remove(p)
    rs = p0.findall(f"{{{A}}}r") + p0.findall(f"{{{A}}}fld")
    if not rs:
        r = etree.SubElement(p0, f"{{{A}}}r"); t = etree.SubElement(r, f"{{{A}}}t"); end = p0.find(f"{{{A}}}endParaRPr")
        if end is not None:
            rp = copy.deepcopy(end); rp.tag = f"{{{A}}}rPr"; r.insert(0, rp); p0.remove(end); p0.append(r)
        rs = [r]
    for r in rs[1:]: p0.remove(r)
    for br in p0.findall(f"{{{A}}}br"): p0.remove(br)
    rs[0].find(f"{{{A}}}t").text = text
def shape(sl, name, nth=0): return [s for s in sl.shapes if s.name == name][nth]
def head(sl, title, sub):
    ph = [s for s in sl.shapes if s.name == "Text 3"]; settext(ph[3].text_frame._txBody, title); settext(ph[4].text_frame._txBody, sub)
def table(sl, rows, rh=None):
    tb = [s for s in sl.shapes if s.has_table][0]; t = tb.table; tbl = t._tbl; trs = tbl.findall(f"{{{A}}}tr")
    while len(trs) - 1 > len(rows) - 1: tbl.remove(trs.pop())
    while len(trs) - 1 < len(rows) - 1: n = copy.deepcopy(trs[-1]); trs[-1].addnext(n); trs.append(n)
    for tr, row in zip(trs, rows):
        for tc, v in zip(tr.findall(f"{{{A}}}tc"), row): settext(tc.find(f"{{{A}}}txBody"), v)
    if rh:
        for tr in trs[1:]: tr.set("h", str(int(rh * 914400)))
    return tb
def pic(sl, path, crop=True):
    p = [s for s in sl.shapes if s.shape_type == 13][0]; _, rid = sl.part.get_or_add_image_part(path)
    blip = p._element.xpath(".//a:blip")[0]; blip.set(f"{{{RN}}}embed", rid); sr = p._element.xpath(".//a:srcRect")
    for x in sr:
        for k in list(x.attrib): del x.attrib[k]
        if crop: x.set("t", "2100"); x.set("b", "2100")
def picslide(title, sub, img, cap, rows, ntitle, ntext, crop=True):
    sl = dup(T_PIC); head(sl, title, sub); pic(sl, img, crop); settext(shape(sl, "그림 설명").text_frame._txBody, cap)
    tb = table(sl, [["번호", "내용"]] + [[f"{i + 1:02d}", r] for i, r in enumerate(rows)], 0.5)
    settext(shape(sl, "강조 제목").text_frame._txBody, ntitle); settext(shape(sl, "강조 내용").text_frame._txBody, ntext)
    bx = [s for s in sl.shapes if s.name.startswith("강조 ") and s.name not in ("강조 제목", "강조 내용")][0]; bx.top = Inches(4.72); bx.height = Inches(1.27)
    shape(sl, "강조 제목").top = Inches(4.8); c = shape(sl, "강조 내용"); c.top = Inches(5.17); c.height = Inches(0.76)
    return sl
def tabslide(title, sub, rows, foot):
    sl = dup(T_TAB); head(sl, title, sub); n = len(rows) - 1; table(sl, rows, min(0.62, 4.3 / n)); settext(shape(sl, "주석").text_frame._txBody, "※ " + foot); return sl
def figslide(title, sub, img, cap, foot):
    sl = dup(T_TAB); head(sl, title, sub); tb = [s for s in sl.shapes if s.has_table][0]; tb._element.getparent().remove(tb._element)
    w = Inches(8.3); sl.shapes.add_picture(img, Inches(0.5 + (12.33 - 8.3) / 2), Inches(1.66), width=w); settext(shape(sl, "주석").text_frame._txBody, "※ " + foot); return sl

NEW = []    # (앞 쪽 번호, 새 쪽)
def add(after, sl): NEW.append((after, sl))

add(48, picslide("6-3A.  구간 케이블의 현장 이송: 릴 카세트와 대차", "한 구간 9가닥(약 717kg)을 릴 카세트 하나로 묶어 대차에 옮겨 싣고 구간 위치까지 운반",
    "n_load.png", "2호 후방 하강장치로 릴 카세트를 대차에 싣는 모습  (개념도 및 AI 생성)",
    ["뱅크 = 탈착식 릴 카세트. 9가닥을 한 축에 수납", "후방 하강장치로 카세트를 대차 적재면까지 하강", "대차 적재면의 위치 핀과 잠금 장치로 고정", "하중 아래 진입 금지. 조작자와 신호수 분리", "카세트 1개 약 0.9t(케이블 717kg + 틀과 커넥터 가정)"],
    "보완 사유", "컨테이너에서 먼 구간은 고정 릴에서 끌어서는 닿지 않음. 구간 단위 카세트를 옮겨 싣는 방식으로 정리. 하강장치 정격 1.2t 이상 검증 필요."))
add(48, picslide("6-3B.  대차 주행 포설", "대차가 구간 경로를 주행하며 케이블을 풀어 놓음. 케이블을 바닥에 끌지 않음",
    "n_pay.png", "대차 주행 포설: 구간분전함 사이를 주행하며 9가닥을 나란히 풀어 놓음  (개념도 및 AI 생성)",
    ["시작 쪽 구간분전함에 9가닥 단말을 먼저 고정", "주행 속도와 릴 송출 속도를 연동(장력 일정)", "9가닥을 한 띠로 나란히 포설. 꼬임과 교차 없음", "도착 쪽 구간분전함 앞에서 정지, 단말 정리", "빈 카세트는 대차에 실은 채 2호로 복귀"],
    "기존 내용과의 관계", "6-4E, 6-4F 의 측면 인출은 컨테이너에 인접한 급전 구간과 분기선에 적용. 먼 구간은 이 쪽의 대차 주행 포설 적용. 케이블 강제 견인 금지 원칙 유지."))
add(48, tabslide("6-3C.  전동 운반대차 제작 조건(목표값)", "릴 카세트 1개를 싣고 야지를 주행하며 포설하는 장비. 수치는 시제품 설계의 출발값",
    [["항목", "목표값과 산정", "확인 방법"],
     ["적재 능력", "1,000kg 이상. 카세트 약 0.9t(케이블 717 + 틀 150 + 커넥터 36kg 가정)", "정하중과 주행 하중 시험"],
     ["접지압", "약 25kPa 이하. 총중량 1.7t ÷ 궤도 접지 면적 0.72㎡", "자갈과 연약 지반 주행 시험"],
     ["주행", "0 ~ 3km/h 무단 변속, 등판 10°, 횡경사 5° 이내", "경사로 제동과 전도 안정 시험"],
     ["구동과 전원", "전동 구동, 축전지 연속 4시간 이상. 저소음", "1회 전개분(8구간) 연속 운전"],
     ["송출 연동", "주행 속도와 릴 송출 동기, 과장력 시 자동 정지", "장력 기록, 케이블 외피 검사"],
     ["제동과 조작", "무전원 제동, 유지조작식 펜던트, 비상정지 2곳 이상", "정전과 신호 두절 시 정지 확인"]],
    "목표값은 이 쪽에서 제안한 출발값이며 제작사 설계와 시제품 시험으로 확정. 접지 면적은 궤도 길이 1.2m × 폭 0.3m × 2줄 가정."))
add(52, tabslide("6-4C-1.  22.9kV 수전 케이블 릴의 제작 조건", "특고압 케이블은 굽힘 반지름과 단말 보호가 릴 치수를 결정",
    [["항목", "적용 조건", "설계 영향"],
     ["허용 굽힘 반지름", "케이블 제조사 값 적용. 차폐 단심 케이블은 통상 바깥지름의 12 ~ 15배", "바깥지름 35mm 가정 시 릴 코어 지름 0.85 ~ 1.05m"],
     ["통전 조건", "릴에서 전부 풀어낸 뒤 통전. 감긴 상태 통전은 열 검증 전 금지", "사용 길이 = 권취 길이로 설계"],
     ["단말", "엘보형 접속재를 붙인 채 수납. 보호캡과 전용 포켓", "릴 양단에 단말 포켓 공간 확보"],
     ["차폐와 접지", "차폐층 접지선을 단말마다 인출, 접지 연속성 확인", "접지 단자와 시험 단자 배치"],
     ["포설 후 시험", "외관, 차폐 연속, 절연 상태를 제조사 기준으로 확인 후 가압", "시험기 수납과 기록 양식"],
     ["장력과 정렬", "허용 장력 이내의 저속 송출, 층간 눌림 방지 정렬", "장력 감지기와 정렬기 필수"]],
    "굽힘 배수와 바깥지름은 일반 값에 따른 예시이며 선정 케이블의 제조사 자료로 대체. 길이와 형식이 정해지면 1호 구획 길이를 다시 배분."))
add(53, figslide("6-4D-1.  2호 단면 치수 검토", "문서의 릴 치수를 컨테이너 내부 단면에 대입한 결과. 수납은 성립하나 여유 부족",
    "sec2.png", "2호 단면 치수 검토", "플랜지 외경과 바닥 프레임은 가정값. 여유가 폭 0.05m, 높이 0.09m 뿐이므로 환망 릴 지름 축소(권취 외경 0.95m 이하) 또는 분기 릴의 한쪽 줄 배치를 CAD 에서 먼저 검토."))
add(57, tabslide("6-5B.  2호 중량 예산(예비)", "2호도 컨테이너 자체 중량 포함 18,000kg 한도. 1호와 같은 방식으로 예산을 세움",
    [["항목", "산정", "중량"],
     ["컨테이너 본체와 보강", "20ft 본체 2,300 + 측면 개방 보강 1,000(가정)", "3,300kg"],
     ["환망 케이블과 커넥터", "5,734.8 + 커넥터 144개 × 2kg", "약 6,023kg"],
     ["환망 뱅크 틀과 구동", "8뱅크 × 250kg(가정)", "2,000kg"],
     ["분기 케이블, 릴, 구동", "720.72 + 릴과 접속부 216 + 구동 36개 × 8kg(가정)", "약 1,225kg"],
     ["대차와 하강장치", "대차 800 + 하강장치 400(가정)", "1,200kg"],
     ["제어반, 보조전원, 수납품", "제어와 축전지 500 + 보호구와 공구 400(가정)", "900kg"],
     ["합계와 여유", "위 항목 합계. 한도 18,000kg", "약 14,648kg / 여유 약 3,352kg"]],
    "케이블 중량은 문서의 산정값, 나머지는 가정에 따른 예산이며 실계량 값이 아님. 우회선과 부대 케이블은 수량 확정 후 여유에서 배정."))
add(57, tabslide("6-5C.  환망 전압 강하 3.69% 보완안", "실제 전류 경로 216m 에서 간선 목표 3.5% 를 넘는 문제의 해결 방안 비교",
    [["방안", "효과", "판정"],
     ["현행", "630A, 216m 에서 14.04V, 3.69%", "목표 3.5% 초과"],
     ["1. 한쪽 급전 전류 한도 설정", "한쪽 급전 운전 전류 595A 이하면 3.5% 이내. TPCS 경보값으로 관리", "권고. 추가 중량 없음"],
     ["2. 분기 길이 제한", "분기 35m 이하면 분기 강하 약 1.3%. 간선 3.7% 와 합쳐 5.0%", "권고. 1과 병행"],
     ["3. 전원 전압 설정 상향", "모선 전압을 1% 높게 설정(약 384V)", "보조 수단. 전원 차량 설정 확인"],
     ["4. 간선 3병렬", "강하 약 2.5%. 케이블 약 1.9t 증가, 뱅크 폭 증가", "부적합. 2호 단면 여유 없음"],
     ["5. 양단 여장 단축", "27m 를 26m 로 줄여도 208m, 3.56%", "효과 부족"]],
    "한쪽 급전은 한 구간 고장 때만 생기는 가장 불리한 조건이며 평상시 양쪽 급전에서는 전류가 나뉨. 방안 1의 595A 는 630 × 3.5 ÷ 3.69 로 구한 값."))
add(63, picslide("6-7D.  접속 작업과 색 구분", "구간분전함마다 9가닥 × 양쪽 = 18개 커넥터를 색과 번호로 대조하며 체결",
    "n_conn.png", "구간분전함의 단극 커넥터 접속: 상, 중성선, 보호 도체를 색으로 구분  (개념도 및 AI 생성)",
    ["상별 색 고리와 회로 ID 를 양쪽에서 대조", "병렬 2가닥은 같은 상의 인접 단자에 체결", "잠금 고리 완전 체결과 흔들림 확인", "미사용 단자와 케이블 끝은 보호캡 유지", "2인 1조: 체결 1명, 점검표 확인 1명"],
    "작업량", "환망 8구간 전체에서 커넥터 체결 144개. 상 순서 오접속은 병렬 가닥의 단락으로 이어지므로 색, 번호, 기구적 오삽입 방지를 함께 적용."))
add(63, tabslide("6-7E.  전개 소요 시간 예비 산정", "기계 작업과 접속 작업을 나눠 추정. 시제품 실증 전의 계획용 수치",
    [["작업", "산정(가정)", "소요"],
     ["거치와 기계 전개(설치 01 ~ 04)", "2대 거치, 수평, 가이드와 대차 준비", "약 40분"],
     ["환망 구간 이송과 포설", "구간당 적재 6 + 이동 2 + 포설 1 + 복귀 2 = 11분, 8구간", "약 90분(대차 1대)"],
     ["환망 접속", "커넥터 144개 × 1.5분 = 216분. 2개 조 병행", "약 110분"],
     ["분기선 포설과 접속", "18회로 × 5분 = 90분. 2개 조 병행", "약 45분"],
     ["검사와 투입 준비", "회로별 연속성, 상 순서, 절연, 접지 확인", "약 40분"],
     ["합계", "포설과 접속을 병행할 때", "약 3.5 ~ 4시간"]],
    "소요 시간은 가정값으로 세운 계획용 추정이며 인원 수와 작업 시간은 시제품 실증 후 확정(6-7 과 같은 원칙). 대차를 2대로 늘리면 포설 시간은 절반."))
add(64, picslide("6-8-1.  차량 통로 횡단과 케이블 보호", "차량이 지나는 곳은 다채널 보호대로 덮고, 그 밖의 구간은 침수와 마찰을 피해 정렬",
    "n_ramp.png", "차량 통로 횡단부: 다채널 케이블 보호대와 양쪽 경고 표지  (개념도 및 AI 생성)",
    ["횡단부는 직각으로 통과, 보호대 채널에 가닥별 수납", "보호대 허용 축하중을 통과 차량 중량과 대조", "양쪽에 경고 표지, 야간에는 반사 표지", "보호대 안 발열 고려: 횡단 길이를 최소화", "물 고임 구간은 받침으로 띄워 포설"],
    "운영 기준", "보호대 안에서는 방열이 나빠지므로 횡단부 온도를 열화상으로 초기 기록. 궤도 차량 통과는 금지하거나 전용 횡단 구조 적용."))
add(65, picslide("6-8B.  회수 작업 모습", "대차가 포설 경로를 되짚어 주행하며 세척, 정렬, 감김을 수행",
    "n_rew.png", "대차 회수: 정지 상태에서 외피를 검사한 뒤 세척 솔과 정렬기를 거쳐 감음  (개념도 및 AI 생성)",
    ["양단 분리와 보호캡 체결 후 회수 시작", "대차 정지 상태에서 외피 손상 검사, 손상 케이블은 표찰", "회전 솔로 흙과 물기 제거 후 정렬 감김", "유지조작식 펜던트, 손으로 케이블 안내 금지", "카세트를 2호 하강장치로 원위치 수납"],
    "점검 기록", "회수 때 가닥별 손상, 커넥터 접점 상태, 감김 층 정렬을 기록해 다음 전개 전 정비 대상 선별."))

# 순서와 구역 반영
lst = prs.slides._sldIdLst; ids = list(lst); orig = ids[:len(SL)]; newids = ids[len(SL):]
for (after, sl), el in zip(NEW, newids): lst.remove(el)
for (after, sl), el in reversed(list(zip(NEW, newids))):
    anchor = [e for e in lst if int(e.get("id")) == ID[after]][0]; anchor.addnext(el)
px = prs.part._element; P14 = "http://schemas.microsoft.com/office/powerpoint/2010/main"
secs = px.findall(f".//{{{P14}}}sldId")
for (after, sl), el in reversed(list(zip(NEW, newids))):
    a = [e for e in secs if e.get("id") == str(ID[after])]
    if a: n = copy.deepcopy(a[0]); n.set("id", el.get("id")); a[0].addnext(n)
prs.save(sys.argv[1]); print("저장", len(prs.slides), "쪽, 구역 표기", len(secs))
