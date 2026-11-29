import sys, copy
from pptx import Presentation
from pptx.util import Inches
from lxml import etree
A = "http://schemas.openxmlformats.org/drawingml/2006/main"; RN = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
prs = Presentation(sys.argv[1]); SL = list(prs.slides)
def ptext(p): return "".join((r.find(f"{{{A}}}t").text or "") for r in p.findall(f"{{{A}}}r"))
def setp(p, text):
    rs = p.findall(f"{{{A}}}r"); rs[0].find(f"{{{A}}}t").text = text
    for r in rs[1:]: p.remove(r)
def find(prefix):
    for sl in prs.slides:
        for s in sl.shapes:
            if s.has_text_frame and s.text_frame.text.startswith(prefix): return sl
def shape(sl, name): return [s for s in sl.shapes if s.name == name][0]
def setshape(sh, text):
    ps = sh.text_frame._txBody.findall(f"{{{A}}}p"); setp(ps[0], text)
    for p in ps[1:]: sh.text_frame._txBody.remove(p)
def head(sl, title, sub): ph = [s for s in sl.shapes if s.name == "Text 3"]; setshape(ph[3], title); setshape(ph[4], sub)
def setpic(sl, path, src=None):
    p = [s for s in sl.shapes if s.shape_type == 13][0]; _, rid = sl.part.get_or_add_image_part(path); p._element.xpath(".//a:blip")[0].set(f"{{{RN}}}embed", rid)
    for x in p._element.xpath(".//a:srcRect"):
        for k in list(x.attrib): del x.attrib[k]
        for k, v in (src or {"t": 2100, "b": 2100}).items(): x.set(k, str(v))
def dup(src):
    new = prs.slides.add_slide(src.slide_layout); tree = new.shapes._spTree
    for el in list(tree):
        if not el.tag.endswith("}nvGrpSpPr") and not el.tag.endswith("}grpSpPr"): tree.remove(el)
    for el in src.shapes._spTree:
        if not el.tag.endswith("}nvGrpSpPr") and not el.tag.endswith("}grpSpPr"): tree.append(copy.deepcopy(el))
    for p in [s for s in new.shapes if s.shape_type == 13]:
        b = p._element.xpath(".//a:blip")[0]; part = src.part.related_part(b.get(f"{{{RN}}}embed")); b.set(f"{{{RN}}}embed", new.part.relate_to(part, "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"))
    return new
def table(sl, rows, rh=None):
    tbl = [s for s in sl.shapes if s.has_table][0].table._tbl; trs = tbl.findall(f"{{{A}}}tr")
    while len(trs) > len(rows): tbl.remove(trs.pop())
    while len(trs) < len(rows): n = copy.deepcopy(trs[-1]); trs[-1].addnext(n); trs.append(n)
    for tr, row in zip(trs, rows):
        if rh and tr is not trs[0]: tr.set("h", str(int(rh * 914400)))
        for tc, v in zip(tr.findall(f"{{{A}}}tc"), row): setp(tc.find(f"{{{A}}}txBody").findall(f"{{{A}}}p")[0], v)
def after(anchor, new):
    lst = prs.slides._sldIdLst; el = list(lst)[-1]; lst.remove(el); a = [e for e in lst if int(e.get("id")) == anchor.slide_id][0]; a.addnext(el)


import re
def rows5(sl, items): table(sl, [["번호", "내용"]] + [[f"{i:02d}", t] for i, t in enumerate(items, 1)])
def title(sl):
    ph = [s for s in sl.shapes if s.name == "Text 3"]
    return ph[3].text_frame.text if len(ph) > 3 and ph[3].text_frame.text.strip() else "-"
def pic(tag, ttl, sub, img, cap, rows, et, ec):
    n = dup(find("6-3B.")); head(n, tag + "  " + ttl, sub); setpic(n, img); setshape(shape(n, "그림 설명"), cap + "  (개념도 및 AI 생성)"); rows5(n, rows)
    setshape(shape(n, "강조 제목"), et); setshape(shape(n, "강조 내용"), ec); return n
NEW = {}
# 흐름 표
n = dup(find("6-5B.")); head(n, "NEW-FLOW  전개와 회수 흐름: 9단계", "컨테이너 운송에서 적재 복귀까지의 순서. 이하 쪽은 이 순서대로 배열")
table(n, [["단계", "작업", "수단과 확인"],
 ["1. 컨테이너 운송", "1호와 2호를 PLS 차량으로 운송. 내부는 운송 고정 상태", "출발 전 고정 점검표(6-12A)"],
 ["2. 배치", "수전점과 환망 중심에 내려놓고 수평과 고정 확인", "작업 구역 차단, 후방 문 앞 공간 확보"],
 ["3. 대차 하차", "2호 후방 문을 열고 대차가 경사판으로 자주 하차", "이동과 제동 확인"],
 ["4. 카세트 안착", "호이스트로 1번 카세트를 문 밖으로 내어 대차에 안착", "모서리 잠금 4곳, 구동 이음쇠 체결"],
 ["5. 포설 지역 이송", "카세트를 실은 대차가 구간 시작점까지 주행", "경로 표지, 유도 인원 1명"],
 ["6. 포설", "시작 쪽 단말 고정 후 주행하며 9가닥을 한 띠로 포설", "주행과 송출 속도 연동"],
 ["7. 망 연결", "구간분전함에 색 구분대로 접속, 검사 후 통전", "절연과 상회전 검사 기록"],
 ["8. 회수", "정전과 분리 후 대차가 경로를 되짚어 세척하며 감음", "외피 검사, 릴 제동 핀"],
 ["9. 적재 복귀", "번호 역순 재적재, 운송 고정 후 PLS 차량에 적재", "고정 점검표 서명"]], 0.42)
setshape(shape(n, "주석"), "※ 4 ~ 6단계는 구간마다 반복(8구간은 8회). 1호 수전 케이블과 전원 인입선은 1호의 고정 전동 릴로 포설(6-9A). 소요 시간은 6-14.")
# 새 단계 쪽
n = pic("NEW-OFF", "3단계: 대차 하차", "2호 후방 문을 열고 대차가 경사판으로 스스로 내려옴. 호이스트를 쓰지 않음", "s_off.png", "대차 하차: 후방 보관 구역의 대차가 경사판을 타고 내려오는 모습. 안쪽에 카세트 더미",
 ["후방 문 개방, 문 고정. 경사판 2장을 바닥 끝에 걸침", "대차 체인 4점과 고임목 해제, 주차 제동 해제", "펜던트로 저속 하차. 경사판 정렬을 신호수가 확인", "평지에서 전진, 후진, 선회, 제동 확인", "문 앞 정지선에 문과 나란히 정렬해 대기"],
 "하차 조건", "경사판 각도 15도 이하(가정). 대차 폭 2.10m 가 문 개구 2.34m 를 지나므로 좌우 여유 0.12m 를 신호수가 확인.")
n = pic("NEW-SEAT", "카세트 안착과 구동 연결", "대차 적재면의 위치 핀에 카세트를 내려놓고 잠근 뒤 릴 구동부를 연결", "s_seat.png", "카세트 안착: 모서리 잠금 손잡이를 채우는 모습. 오른쪽 끝에 릴 구동 전동기와 축 이음쇠",
 ["위치 핀 4곳에 맞춰 천천히 하강", "모서리 잠금 4곳 체결 후 걸이대 분리", "축 끝 이음쇠를 대차의 구동 전동기에 체결", "9가닥 단말을 안내 롤러 홈에 하나씩 걸침", "릴 제동 핀 해제. 저속 시험 회전으로 연결 확인"],
 "한 번에 1개", "대차 1대에 카세트 1개(약 0.90t). 안착부터 출발까지 약 6분(가정). 잠금 전에는 걸이대를 분리하지 않음.")
n = pic("NEW-MOVE", "5단계: 포설 지역 이송", "카세트를 실은 대차가 구간 시작점의 구간분전함까지 주행", "s_move.png", "포설 지역 이송: 표지 깃발을 따라 구간분전함으로 주행. 케이블은 아직 풀지 않은 상태",
 ["경로를 미리 답사해 표지 깃발 설치", "단말을 안내 롤러에 고정한 채 릴 제동 상태로 주행", "속도 3km/h 이하, 등판 10도와 횡경사 5도 이내", "조작자는 대차 뒤쪽 옆에서 거리를 두고 동행", "구간 시작점 분전함 앞 2m 에 정지"],
 "이동 거리", "환망 최대 전개 반경 약 99m. 가장 먼 구간도 편도 약 2분(가정). 대차 접지압 약 22kPa 로 자갈과 풀밭 주행 가능.")
n = pic("NEW-CONN", "7단계: 망 연결", "포설한 9가닥을 구간분전함에 색 구분대로 접속하고 검사 후 통전", "s_conn2.png", "망 연결: 구간분전함 하부 접속구에 단극 커넥터를 색 고리에 맞춰 체결하는 모습",
 ["전원 차단과 무전압 확인 후 접속 시작", "색 고리 대조: 상선 3색 × 2, 중성선 2, 접지선 1", "접지선을 가장 먼저, 상선을 가장 나중에 체결", "체결 후 잠금 확인, 남은 보호캡은 깨끗한 깔개 위 보관", "절연저항과 상회전 검사 기록 후 TPCS 설치 점검"],
 "통전 조건", "8구간을 모두 접속해 환망을 닫은 뒤 TPCS 설치 점검으로 장치 인식과 환망 순서를 확인하고 운용 개시.")

# 1호 수전 케이블 2롤
s9 = find("6-4C-2."); setpic(s9, "m_hv3.png"); head(s9, "6-4C-2.  1호 수전 케이블의 전동 릴 포설", "22.9kV 수전 케이블 2롤을 컨테이너 안의 전동 릴 2대에서 직접 풀고 감음. 릴은 탈거하지 않음")
setshape(shape(s9, "그림 설명"), "1호 수전 케이블 포설: 고정 전동 릴 2대에서 2가닥을 나란히 수전반까지  (개념도 및 AI 생성)")
setshape(shape(s9, "강조 내용"), "1호는 굵은 수전 케이블 2롤뿐이어서 고정 전동 릴 적용. 2호 환망은 구간이 여럿이고 흩어져 있어 릴 카세트와 대차 방식 적용.")
rows5(s9, ["수전 케이블 2롤(빨강 1, 검정 1). 릴 2대는 컨테이너에 고정", "릴마다 송출 롤러와 곡률 가이드로 굽힘 반지름 유지", "지면 롤러 받침 2줄 위로 나란히 포설. 끌림 방지", "단말은 보호캡을 씌운 채 수전반 앞 거치대까지", "특고압 구역 차단, 조작자와 신호수 분리"])
for p in find("6-2.  수송")._element.iter(f"{{{A}}}p"):
    if "(6-3A ~ 6-3C)" in ptext(p): setp(p, ptext(p).replace("(6-3A ~ 6-3C)", "(NEWREF)"))
ORDER = [("6-1.", "6-1."), ("NEW-FLOW", "6-2."), ("6-4.", "6-3."), ("6-4C.", "6-3A."), ("6-4C-1.", "6-3B."), ("6-4D.", "6-3C."), ("6-4D-1.", "6-3D."), ("6-3C.", "6-3E."), ("6-3C-1.", "6-3F."), ("6-3C-2.", "6-3G."),
 ("6-2.", "6-4."), ("6-4A.", "6-4A."), ("6-4B.", "6-5."), ("6-7.", "6-5A."), ("NEW-OFF", "6-6."), ("6-3A.", "6-7."), ("NEW-SEAT", "6-7A."), ("NEW-MOVE", "6-8."), ("6-3B.", "6-9."), ("6-4C-2.", "6-9A."), ("6-8-1.", "6-9B."),
 ("NEW-CONN", "6-10."), ("6-7D.", "6-10A."), ("6-8B.", "6-11."), ("6-8C.", "6-12."), ("6-8D.", "6-12A."), ("6-8E.", "6-12B."),
 ("6-3.", "6-13."), ("6-5.", "6-13A."), ("6-5A.", "6-13B."), ("6-5B.", "6-13C."), ("6-5C.", "6-13D."), ("6-5D.", "6-13E."), ("6-6.", "6-13F."), ("6-7E.", "6-14."), ("6-8.", "6-15."), ("6-9.", "6-16."), ("6-9A.", "6-16A."), ("6-10.", "6-17."), ("6-11.", "6-18.")]
DROP = {"6-4E.": "6-9A", "6-4F.": "6-9A", "6-6A.": "6-3", "6-7A.": "6-5A", "6-7B.": "6-9", "6-7C.": "6-10", "6-8A.": "6-11", "6-12.": "6-3D"}
RETITLE = {"6-4.": "1단계: 컨테이너 운송", "6-5.": "2단계: 배치와 작업 구역", "6-7.": "4단계: 카세트 반출", "6-9.": "6단계: 대차 주행 포설", "6-11.": "8단계: 회수", "6-12.": "9단계: 카세트 재적재", "6-12A.": "9단계: 운송 고정", "6-3.": "2대 구성과 케이블 수납 범위", "6-3A.": "1호 내부 구획과 수납", "6-3C.": "2호 내부 배치와 수납", "6-3E.": "전동 운반대차(AGV) 제작 조건(목표값)"}
def key(sl): return title(sl).split()[0]
by = {}
for sl in prs.slides:
    k = key(sl)
    if k.startswith(("6-", "NEW-")): by.setdefault(k, sl)
ch6 = [sl for sl in prs.slides if key(sl).startswith(("6-", "NEW-"))]
assert set(by) == {a for a, _ in ORDER} | set(DROP), (set(by) ^ ({a for a, _ in ORDER} | set(DROP)))
# 참조 번호 바꾸기(새 쪽에 적은 번호는 이미 새 번호이므로 제외)
MAP = {a.rstrip("."): b.rstrip(".") for a, b in ORDER if not a.startswith("NEW")}; MAP.update(DROP and {a.rstrip("."): b for a, b in DROP.items()})
newk = {"NEW-FLOW", "NEW-OFF", "NEW-SEAT", "NEW-MOVE", "NEW-CONN"}
pat = re.compile(r"(?<![\d.\w-])6-\d+[A-Z]?(?:-\d)?(?![\d])")
for sl in prs.slides:
    k = key(sl)
    if k in newk: continue
    ph = [s for s in sl.shapes if s.name == "Text 3"]
    for t in sl._element.iter(f"{{{A}}}t"):
        if t.text and "6-" in t.text: t.text = pat.sub(lambda m: MAP.get(m.group(0), m.group(0)), t.text)
# 제목 지정
for a, b in ORDER:
    sl = by[a]; ph = [s for s in sl.shapes if s.name == "Text 3"][3]; old = ph.text_frame.text
    rest = old.split(None, 1)[1] if len(old.split(None, 1)) > 1 else ""
    setshape(ph, b + "  " + RETITLE.get(b, rest))
# 순서 바꾸기와 삭제
lst = prs.slides._sldIdLst; ids = {sl.slide_id: el for sl, el in zip(prs.slides, list(lst))}
el_of = {k: ids[sl.slide_id] for k, sl in by.items()}
pos = list(lst).index(ids[ch6[0].slide_id])
for a in DROP: prs.part.drop_rel(el_of[a].get(f"{{{RN}}}id")); lst.remove(el_of[a])
for a, _ in ORDER: lst.remove(el_of[a])
for i, (a, _) in enumerate(ORDER): lst.insert(pos + i, el_of[a])
for t in prs.slides._sldIdLst.getparent().iter():
    pass
for p in find("6-4.  1단계")._element.iter(f"{{{A}}}p"):
    if ptext(p).startswith("릴 컨테이너 2대. 1호는"): setp(p, "1호 고정 전동 릴, 2호 릴 카세트와 대차")
for sl in prs.slides:
    for t in sl._element.iter(f"{{{A}}}t"):
        if t.text and "(NEWREF)" in t.text: t.text = t.text.replace("(NEWREF)", "(6-6 ~ 6-9)")
prs.save(sys.argv[2]); print("저장", len(prs.slides))
