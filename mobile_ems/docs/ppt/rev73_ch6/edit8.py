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
from pptx.util import Inches as IN
A16 = "http://schemas.microsoft.com/office/drawing/2014/main"
def title(sl):
    ph = [s for s in sl.shapes if s.name == "Text 3"]
    return ph[3].text_frame.text if len(ph) > 3 and ph[3].text_frame.text.strip() else "-"
def key(sl): return title(sl).split()[0]
# 표의 열, 행 식별값 중복 제거(파워포인트에서 칸이 비어 보이는 원인)
n = 0
for sl in prs.slides:
    for sh in sl.shapes:
        if sh.has_table:
            for tag, base in (("colId", 20000), ("rowId", 10000)):
                els = list(sh.table._tbl.iter(f"{{{A16}}}{tag}"))
                if len({e.get("val") for e in els}) != len(els):
                    for i, e in enumerate(els): e.set("val", str(base + i))
                    n += 1
print("식별값 정리", n)
def cell(sl, r, c, text):
    tbl = [s for s in sl.shapes if s.has_table][0].table._tbl; tc = tbl.findall(f"{{{A}}}tr")[r].findall(f"{{{A}}}tc")[c]; setp(tc.find(f"{{{A}}}txBody").findall(f"{{{A}}}p")[0], text)
s = find("6-16.  보호구"); cell(s, 5, 0, "후방 구역"); cell(s, 5, 1, "케이블 보호대, 롤러 받침 및 가이드 부품"); cell(s, 5, 2, "대차, 경사판, 펜던트, 걸이대 및 예비 솔")
cell(s, 1, 0, "전방 건조함(그림 번호 2, 3)"); 
for p in s._element.iter(f"{{{A}}}p"):
    if ptext(p).startswith("※ 수량은 작업 인원"): setp(p, "※ 위치는 6-3 과 6-3A 의 구성 그림 참조. 2호의 수납은 전방 구역의 B면 쪽 폭 1.10m(A면 쪽 1.20m 는 분기 릴 선반), B면 점검문으로 접근. 수량은 작업 인원과 회로 수로 확정하고 수납물도 중량표에 포함.")
for p in find("6-16A.")._element.iter(f"{{{A}}}p"):
    if ptext(p).startswith("※ 수납 우선"): setp(p, "※ 위치는 6-3 의 구성 그림 참조: 추가 케이블은 후방 전용랙(번호 8), 예비품과 무거운 공구는 전방 하단 서랍(번호 3). 릴 회전과 케이블 경로에 간섭 금지. 2호도 총중량 18t 이내 별도 검증.")
def full(tag, ttl, sub, img, note):
    n = dup(find("6-3D.")); head(n, tag + "  " + ttl, sub)
    pc = [s for s in n.shapes if s.shape_type == 13][0]; _, rid = n.part.get_or_add_image_part(img); pc._element.xpath(".//a:blip")[0].set(f"{{{RN}}}embed", rid)
    pc.width, pc.height = IN(11.7), IN(11.7 * 500 / 1188); pc.left, pc.top = int((prs.slide_width - pc.width) / 2), IN(1.62)
    setshape(shape(n, "주석"), note); return n
n1 = full("NEW1", "1호 컨테이너 구성", "수전 케이블과 전원 인입선의 고정 전동 릴, 보호구와 검사기, 추가 케이블과 예비품의 위치", "comp1.png", "※ 번호는 그림 속 위치. 수납 품목은 6-16, 추가 케이블과 예비품의 예산은 6-16A, 수전 케이블 릴의 제작 조건은 6-3C.")
n2 = full("NEW2", "2호 컨테이너 구성", "환망 릴 카세트, 분기 릴 선반, 호이스트, 대차 보관, 보호구와 검사기 수납의 위치와 평면 배치", "comp2.png", "※ 번호는 그림 속 위치. 치수와 여유는 6-3D, 대차는 6-3E ~ 6-3H, 수납 품목은 6-16.")
ORDER = [("NEW1", "6-3."), ("NEW2", "6-3A."), ("6-3.", "6-3B."), ("6-3B.", "6-3C.")]
DROP = {"6-3A.": "6-3", "6-3C.": "6-3A"}
MAP = {"6-3": "6-3B", "6-3B": "6-3C", "6-3A": "6-3", "6-3C": "6-3A"}
by = {}
for sl in prs.slides: by.setdefault(key(sl), sl)
pat = re.compile(r"(?<![\d.\w-])6-\d+[A-Z]?(?:-\d)?(?![\d])")
for sl in prs.slides:
    if key(sl) in ("NEW1", "NEW2") or sl in (n1, n2): continue
    edited = sl in (find("6-16.  보호구"), find("6-16A."))
    for t in sl._element.iter(f"{{{A}}}t"):
        if t.text and "6-" in t.text and not (edited and ("구성 그림" in t.text)): t.text = pat.sub(lambda m: MAP.get(m.group(0), m.group(0)), t.text)
for a, b in ORDER:
    ph = [s for s in by[a].shapes if s.name == "Text 3"][3]; old = ph.text_frame.text; setshape(ph, b + "  " + old.split(None, 1)[1])
lst = prs.slides._sldIdLst; ids = {sl.slide_id: el for sl, el in zip(prs.slides, list(lst))}
el = {k: ids[sl.slide_id] for k, sl in by.items()}
anchor = el["6-2."]
for a in DROP: prs.part.drop_rel(el[a].get(f"{{{RN}}}id")); lst.remove(el[a])
for a, _ in ORDER: lst.remove(el[a])
pos = list(lst).index(anchor) + 1
for i, (a, _) in enumerate(ORDER): lst.insert(pos + i, el[a])
prs.save(sys.argv[2]); print("저장", len(prs.slides))
