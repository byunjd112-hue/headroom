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
from pptx.util import Inches as IN, Emu
def title(sl):
    ph = [s for s in sl.shapes if s.name == "Text 3"]
    return ph[3].text_frame.text if len(ph) > 3 and ph[3].text_frame.text.strip() else "-"
def key(sl): return title(sl).split()[0]
ORDER = [("6-1.", "6-1."), ("6-2.", "6-2."), ("6-3.", "6-3."), ("6-3A.", "6-3A."), ("6-3B.", "6-3B."), ("6-3D.", "6-3C."), ("6-3C.", "6-3D."),
 ("6-3H.", "6-4."), ("6-3E.", "6-4A."), ("6-3F.", "6-4B."), ("6-3G.", "6-4C."),
 ("6-4.", "6-5."), ("6-4A.", "6-5A."), ("6-5.", "6-6."), ("6-5A.", "6-6A."), ("6-6.", "6-7."), ("6-7.", "6-8."), ("6-7A.", "6-8A."), ("6-8.", "6-9."),
 ("6-9.", "6-10."), ("6-9A.", "6-10A."), ("6-9B.", "6-10B."), ("6-10.", "6-11."), ("6-15.", "6-12."), ("6-15A.", "6-12A."), ("6-11.", "6-13."),
 ("6-12.", "6-14."), ("6-12A.", "6-14A."), ("6-12B.", "6-14B."), ("6-14.", "6-15."), ("6-16.", "6-16."), ("6-16B.", "6-16A."), ("6-16A.", "6-16B."),
 ("6-17.", "6-17."), ("6-17A.", "6-17A."), ("6-13.", "6-18."), ("6-13A.", "6-18A."), ("6-13B.", "6-18B."), ("6-13C.", "6-18C."), ("6-13D.", "6-18D."), ("6-13E.", "6-18E."), ("6-13F.", "6-18F."), ("6-18.", "6-19.")]
DROP = {"6-10A.": "6-11"}
RETITLE = {"6-12.": "운용: 정상 운영과 이상 대응", "6-4.": "대차(AGV) 외형과 구성"}
by = {}
for sl in prs.slides:
    if key(sl).startswith("6-"): by.setdefault(key(sl), sl)
assert set(by) == {a for a, _ in ORDER} | set(DROP), set(by) ^ ({a for a, _ in ORDER} | set(DROP))
MAP = {a.rstrip("."): b.rstrip(".") for a, b in ORDER}; MAP.update({a.rstrip("."): b for a, b in DROP.items()})
pat = re.compile(r"(?<![\d.\w-])6-\d+[A-Z]?(?:-\d)?(?![\d])")
for sl in prs.slides:
    for t in sl._element.iter(f"{{{A}}}t"):
        if t.text and "6-" in t.text: t.text = pat.sub(lambda m: MAP.get(m.group(0), m.group(0)), t.text)
for a, b in ORDER:
    ph = [s for s in by[a].shapes if s.name == "Text 3"][3]; old = ph.text_frame.text; setshape(ph, b + "  " + RETITLE.get(b, old.split(None, 1)[1]))
for p in by["6-2."]._element.iter(f"{{{A}}}p"):
    if ptext(p).startswith("※ 4 ~ 6단계"): setp(p, ptext(p) + " 통전 뒤 운용 중 점검은 6-12.")
lst = prs.slides._sldIdLst; ids = {sl.slide_id: el for sl, el in zip(prs.slides, list(lst))}
el = {k: ids[sl.slide_id] for k, sl in by.items()}
pos = list(lst).index(el["6-1."])
for a in DROP: prs.part.drop_rel(el[a].get(f"{{{RN}}}id")); lst.remove(el[a])
for a, _ in ORDER: lst.remove(el[a])
for i, (a, _) in enumerate(ORDER): lst.insert(pos + i, el[a])

# 옛 구조 표현 정리
SUB = {
 "대차, 브레이크, 정렬기 및 비상정지 확인": None,
 "송전 회로 운전 중 드라이브 기동 차단": "통전 중 1호 릴 구동과 대차 회수 조작 차단",
 "릴 구동": "릴과 대차",
 "거치와 기계 전개(설치 01 ~ 04)": "거치와 기계 전개(1 ~ 3단계)",
 "2대 거치, 수평, 가이드와 대차 준비": "2대 거치, 수평, 문 개방, 대차 하차",
 "모든 전동릴과 양면 가이드에 공통 적용하는 설계 요구": "1호 전동 릴, 2호 호이스트, 대차에 공통 적용하는 설계 요구",
 "A/B 선택 확정, 가이드 고정, 가드 정상": "문 고정, 가이드 고정, 카세트 잠금과 구동 이음 체결 확인",
 "미확정, 도어 이탈 및 지지다리 불량 시 정지": "문 이탈, 잠금 미체결, 하중 초과 시 정지",
 "A/B면, 제어반 및 펜던트에서 접근 가능": "문틀, 제어반, 펜던트, 대차에서 접근 가능",
 "각 릴, 양면 경로, 대차 도킹, 구조 및 CG 도면": "각 릴, 카세트, 호이스트, 대차, 구조 및 CG 도면",
 "A/B 포설, 권취, 제동, 비상정지 및 정전 시험": "포설, 권취, 제동, 비상정지 및 정전 시험",
 "01과 02는 서로 다른 역할의 컨테이너. 모든 운용 장비는 지정 수납함과 도킹부에 고정": "01과 02는 서로 다른 역할의 컨테이너. 모든 운용 장비는 지정 수납함과 고정 자리에 잠금",
 "운송 상태와 장비 식별  (개념도 및 AI 생성)": "운송 상태: 01은 긴 측면 덮개, 02는 후방 문과 전방 점검문을 닫고 잠근 모습  (개념도 및 AI 생성)",
 "짧은 전면: 제어반과 장비 식별판 고정": "짧은 전면: 제어반과 장비 번호. 02 는 전방 측면에 점검문",
}
for sl in prs.slides:
    for p in sl._element.iter(f"{{{A}}}p"):
        t = ptext(p)
        if SUB.get(t): setp(p, SUB[t])
s = find("6-6A."); table(s, [["역할", "수행 업무", "완료 기록"],
 ["현장책임", "지반, 진입, 우천, 차량 교차 및 출입통제 계획 승인", "설치 위치, 회로도 및 위험성 검토"],
 ["전기 담당", "전원별 격리점, 역송 가능성, 접지 방식 확인. 22.9kV 접속과 시험", "작업허가, 격리 목록 및 회로 ID"],
 ["호이스트 조작", "2호 카세트 반출과 재적재, 걸이대 체결, 모서리 잠금 확인", "하중 시험 기록, 잠금 점검표"],
 ["대차 조작", "대차 하차, 주행, 포설과 회수 조작. 1호 전동 릴 조작 겸임", "대차 점검표, 장력 기록"],
 ["신호 및 감시", "하중 아래 진입 통제, 케이블 경로 감시, 정지 신호 전달", "무전과 유선 신호 확인"],
 ["접속 조", "구간분전함 접속, 색 고리 대조, 절연과 상회전 검사", "접속 기록, 검사 성적"],
 ["공통 준비", "전압에 적합한 보호구 및 계측기, 교정 및 시험 유효기간 확인", "보호구 및 계측기 대장"]], 0.5)
for p in s._element.iter(f"{{{A}}}p"):
    if ptext(p).startswith("※ 예비 산정은 운용 5명"): setp(p, "※ 예비 산정은 겸임을 넣어 운용 6명 안팎(가정), 약 3.5 ~ 4시간(6-15). 시제품 실증 후 확정. 22.9kV 접속과 시험은 자격과 작업 절차를 갖춘 담당자가 수행.")
setpic(find("6-5A."), "t_trans.png")
# 여백과 글자 크기 통일
n1 = n2 = n3 = 0
for idx, sl in enumerate(prs.slides, 1):
    names = {s.name for s in sl.shapes}
    pics = [s for s in sl.shapes if s.shape_type == 13]
    if "그림 설명" in names and pics and abs(pics[0].width / 914400 - 7.92) < 0.05:
        n1 += 1; CROP = any(x.get("l") or x.get("r") for x in pics[0]._element.xpath(".//a:srcRect")); PH = 8.28 / 1.855 if CROP else 4.6575
        for s in sl.shapes:
            if s.shape_type == 13 or s.name == "그림 테두리":
                s.left, s.top, s.width, s.height = IN(0.5), IN(1.72), IN(8.28), IN(PH)
                if not CROP:
                    for x in s._element.xpath(".//a:srcRect"):
                        for k in list(x.attrib): del x.attrib[k]
            elif s.name == "그림 설명": s.left, s.top, s.width = IN(0.5), IN(1.72 + PH + 0.03), IN(8.28)
            elif s.has_table:
                f = 3.90 / (s.width / 914400); s.left, s.width = IN(8.93), IN(3.90)
                for gc in s.table._tbl.find(f"{{{A}}}tblGrid").findall(f"{{{A}}}gridCol"): gc.set("w", str(int(int(gc.get("w")) * f)))
            elif s.name == "강조 제목": s.left, s.top, s.width = IN(9.09), IN(4.98), IN(3.58)
            elif s.name == "강조 내용": s.left, s.top, s.width, s.height = IN(9.09), IN(5.35), IN(3.58), IN(1.15)
            elif s.name.startswith("강조"): s.left, s.top, s.width, s.height = IN(8.93), IN(4.90), IN(3.90), IN(1.6775)
    elif len(pics) == 1 and not any(s.has_table for s in sl.shapes) and pics[0].width > IN(9) and "주석" in names:
        n2 += 1; p = pics[0]; p.left, p.top, p.width, p.height = IN(0.5), IN(1.72), IN(12.33), IN(12.33 * 453 / 1188)
    for s in sl.shapes:
        if s.has_table:
            for r in s.table._tbl.findall(f"{{{A}}}tr")[0].iter(f"{{{A}}}rPr"):
                if r.get("sz") == "1600": r.set("sz", "1400"); n3 += 1
        if "Slide Number" in s.name and s.has_text_frame and s.text_frame.text.strip():
            rs = list(s._element.iter(f"{{{A}}}t"))
            if rs: rs[0].text = str(idx); [r.getparent().getparent().remove(r.getparent()) for r in rs[1:]]
A16 = "http://schemas.microsoft.com/office/drawing/2014/main"
for sl in prs.slides:
    for sh in sl.shapes:
        if sh.has_table:
            for tag, base in (("colId", 20000), ("rowId", 10000)):
                els = list(sh.table._tbl.iter(f"{{{A16}}}{tag}"))
                if len({e.get("val") for e in els}) != len(els):
                    for i, e in enumerate(els): e.set("val", str(base + i))
print("그림 쪽", n1, "전면 그림", n2, "표 머리글", n3)
prs.save(sys.argv[2]); print("저장", len(prs.slides))
