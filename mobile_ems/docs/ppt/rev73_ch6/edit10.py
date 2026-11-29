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


from pptx.util import Inches as IN
A16 = "http://schemas.microsoft.com/office/drawing/2014/main"
def title(sl):
    ph = [s for s in sl.shapes if s.name == "Text 3"]
    return ph[3].text_frame.text if len(ph) > 3 else "-"
TPL = find("6-10.  6단계"); REF3 = find("6-18C.")
def remove(sl):
    lst = prs.slides._sldIdLst
    for s2, el in zip(prs.slides, list(lst)):
        if s2 is sl: prs.part.drop_rel(el.get(f"{{{RN}}}id")); lst.remove(el); return
def geom(sh, x, y, w, h=None):
    sh.left, sh.top, sh.width = IN(x), IN(y), IN(w)
    if h is not None: sh.height = IN(h)
def settable(sh, rows, x, y, w, widths, rh):
    tbl = sh.table._tbl; trs = tbl.findall(f"{{{A}}}tr")
    while len(trs) > len(rows): tbl.remove(trs.pop())
    while len(trs) < len(rows): n = copy.deepcopy(trs[-1]); trs[-1].addnext(n); trs.append(n)
    for tr, row in zip(trs, rows):
        if tr is not trs[0]: tr.set("h", str(int(rh * 914400)))
        for tc, v in zip(tr.findall(f"{{{A}}}tc"), row): setp(tc.find(f"{{{A}}}txBody").findall(f"{{{A}}}p")[0], v)
    sh.left, sh.top, sh.width = IN(x), IN(y), IN(w); sh.height = IN(0.36 + rh * (len(rows) - 1))
    for gc, f in zip(tbl.find(f"{{{A}}}tblGrid").findall(f"{{{A}}}gridCol"), widths): gc.set("w", str(int(w * f * 914400)))
OLD = []
def build(old_key, img, cap, rows, widths, rh, box, three=False, extra=None, box2=None, PW=6.4):
    old = find(old_key); ttl = title(old); sub = [s for s in old.shapes if s.name == "Text 3"][4].text_frame.text
    n = dup(TPL); head(n, ttl, sub); setpic(n, img, {}); PH = PW * 752 / 1344; TX = 0.5 + PW + 0.15; TW = 12.83 - TX
    for s in n.shapes:
        if s.shape_type == 13 or s.name == "그림 테두리": geom(s, 0.5, 1.72, PW, PH)
        elif s.name == "그림 설명": geom(s, 0.5, 1.72 + PH + 0.03, PW); setshape(s, cap + "  (개념도 및 AI 생성)")
    tb = [s for s in n.shapes if s.has_table][0]
    if three:
        new = copy.deepcopy([s for s in REF3.shapes if s.has_table][0]._element); tb._element.addnext(new); tb._element.getparent().remove(tb._element); tb = [s for s in n.shapes if s.has_table][0]
    settable(tb, rows, TX, 1.72, TW, widths, rh)
    by = 1.72 + PH + 0.30; bh = 6.58 - by
    for s in n.shapes:
        if s.name == "강조 제목": geom(s, 0.66, by + 0.07, PW - 0.32); setshape(s, box[0])
        elif s.name == "강조 내용": geom(s, 0.66, by + 0.42, PW - 0.32, bh - 0.48); setshape(s, box[1])
        elif s.name.startswith("강조"): geom(s, 0.5, by, PW, bh)
    ty = 1.72 + 0.36 + rh * (len(rows) - 1) + (0.38 if box2 else 0.15)
    if extra:
        _, rid = n.part.get_or_add_image_part(extra); pe = copy.deepcopy([s for s in n.shapes if s.shape_type == 13][0]._element); n.shapes._spTree.append(pe)
        p2 = [s for s in n.shapes if s.shape_type == 13][-1]; p2._element.xpath(".//a:blip")[0].set(f"{{{RN}}}embed", rid); w2 = 5.0; h = w2 * 250 / 1056; geom(p2, 12.83 - w2, 6.58 - h, w2, h)
    if box2:
        els = [s for s in n.shapes if s.name.startswith("강조")]; cp = [copy.deepcopy(e._element) for e in els]
        for c in cp: n.shapes._spTree.append(c)
        new = list(n.shapes)[-len(cp):]
        for s in new:
            if s.name == "강조 제목": geom(s, TX + 0.16, ty + 0.07, TW - 0.32); setshape(s, box2[0])
            elif s.name == "강조 내용": geom(s, TX + 0.16, ty + 0.42, TW - 0.32, 6.58 - ty - 0.48); setshape(s, box2[1])
            else: geom(s, TX, ty, TW, 6.58 - ty)
    after(old, n); OLD.append(old); return n
build("6-3.  1호", "mk1.png", "1호 내부: 옆벽을 걷어 낸 절단면. 번호는 오른쪽 표의 번호", [["번호", "구분", "내용"],
 ["1", "제어반", "릴 조작, 비상정지, 상태 표시"], ["2", "건조함", "22.9kV 보호구, 검전기, 절연봉, 접지기구. 위 칸은 계측함"],
 ["3", "중량 서랍", "절연 공구, 토크렌치, 단말 전용공구, 예비 부품(상한 650kg)"], ["4", "수전 릴 1", "22.9kV 수전 케이블(빨강). 고정 전동 릴"],
 ["5", "수전 릴 2", "22.9kV 수전 케이블(검정). 고정 전동 릴"], ["6", "고압 칸막이", "특고압 구획과 저압 구획 분리"],
 ["7", "인입선 릴", "전원차량 7대용 30m 인입선. 차량 번호별 고정 전동 릴"], ["8", "후방 수납", "케이블 보호대, 롤러 받침, 접지봉. 추가 케이블 전용랙(상한 1,200kg)"]],
 [0.11, 0.21, 0.68], 0.5, ["풀고 감는 방법과 수납", "릴은 모두 고정. 긴 측면을 열고 전동으로 풀고 감음. 추가 수납 합계 2,800kg 은 예산 상한(6-16B). 소화기와 구급함은 문 옆 바깥쪽."], three=True)
build("6-3A.", "mk2.png", "2호 내부: A면에서 본 절단면. 수납은 반대쪽 B면. 번호는 오른쪽 표의 번호", [["번호", "구분", "내용"],
 ["1", "제어반", "호이스트 전원, 조명, 상태 표시"], ["2", "분기 릴 선반", "A면 쪽 폭 1.20m. 휴대 릴 36개. 4단 × 축 2줄 × 5개 = 40자리"],
 ["3", "전방 수납", "B면 쪽 폭 1.10m. 건조함, 계측함, 중량 서랍. 약 400kg(가정)"], ["4", "릴 카세트", "환망 간선. 카세트 8개(2층 × 4줄), 카세트마다 릴 9개"],
 ["5", "호이스트", "천장 주행 레일과 수평 걸이대. 신축 레일로 문 밖 약 1m"], ["6", "대차 보관", "대차(AGV) 1대. 체인 4점 고정. 경사판, 펜던트 함께 보관"],
 ["7", "후방 문", "카세트와 대차가 나오는 유일한 출구"]],
 [0.11, 0.21, 0.68], 0.44, ["풀고 감는 방법", "카세트는 후방 문으로 내려 대차가 현장에서 포설과 회수. 분기 릴은 사람이 들고 가서 포설. 전방 수납은 B면 점검문으로 접근(오른쪽 아래 사진)."], three=True, extra="plan.png")
build("6-3C.", "dim2.png", "2호 절단면에 계산 치수를 표기. 그림 속 비율은 실제 치수와 다를 수 있음", [["항목", "산식", "값"],
 ["길이: 전후방 구역", "1.10 + 1.30", "2.40m"], ["길이: 카세트 4줄", "플랜지 0.85 × 4", "3.40m"], ["길이 여유", "5.90 에서 5.80 을 뺀 값", "0.10m(1.7%)"],
 ["높이: 바닥 틀 + 2층", "0.10 + 0.85 × 2", "1.80m"], ["높이 여유", "2.39 에서 1.80 을 뺀 값", "0.59m(25%)"],
 ["폭: 카세트 길이", "릴 9개 × 0.22 + 틀 0.22", "2.20m"], ["폭: 문 개구 여유", "2.34 에서 2.20 을 뺀 값", "0.14m(6.0%)"], ["폭: 전방 구역", "릴 1.20 + 칸막이 0.05 + 수납 1.10", "2.35m"]],
 [0.32, 0.44, 0.24], 0.36, ["그림 보는 법", "큰 원판 1개는 카세트 1개의 옆면. 그 뒤쪽(폭 방향)으로 릴 9개가 한 축에 나란히 놓임. 카세트 8개 × 릴 9개 = 72가닥."], three=True,
 box2=["판정", "2층 × 4줄로 카세트 8개(환망 8구간) 수납. 3층은 2.65m 가 필요해 불가. 플랜지 0.85m, 릴 폭 0.22m, 바닥 틀 0.10m 는 가정값. 호이스트는 걸이 높이 0.35m 이하의 저상형 필요."])
for o in OLD: remove(o)
# 표 모양 통일: 머리글과 첫 열
n = 0
for sl in prs.slides:
    for sh in sl.shapes:
        if not sh.has_table: continue
        trs = sh.table._tbl.findall(f"{{{A}}}tr")
        for ri, tr in enumerate(trs):
            for ci, tc in enumerate(tr.findall(f"{{{A}}}tc")):
                pr = tc.find(f"{{{A}}}tcPr")
                if pr is not None:
                    for k, v in (("marL", "73152"), ("marR", "73152"), ("marT", "27432"), ("marB", "27432"), ("anchor", "ctr")): pr.set(k, v)
                    sf = pr.find(f"{{{A}}}solidFill")
                    if sf is None: sf = etree.SubElement(pr, f"{{{A}}}solidFill")
                    for c in list(sf): sf.remove(c)
                    etree.SubElement(sf, f"{{{A}}}schemeClr").set("val", "accent2" if ri == 0 else "bg1")
                    for ln in ("lnL", "lnR", "lnT", "lnB"):
                        l = pr.find(f"{{{A}}}{ln}")
                        if l is not None:
                            for c in l.iter(f"{{{A}}}srgbClr"): c.set("val", "E0D7C8")
                for p in tc.iter(f"{{{A}}}p"):
                    pp = p.find(f"{{{A}}}pPr")
                    if pp is None: pp = etree.SubElement(p, f"{{{A}}}pPr"); p.remove(pp); p.insert(0, pp)
                    if ri == 0 or ci == 0: pp.set("algn", "ctr")
                    for r in list(p.iter(f"{{{A}}}rPr")) + list(p.iter(f"{{{A}}}endParaRPr")):
                        r.set("sz", "1400" if ri == 0 else "1200")
                        if r.tag.endswith("}rPr"):
                            if ri == 0 or ci == 0: r.set("b", "1")
                            elif r.get("b"): del r.attrib["b"]
                            if ri == 0:
                                for c in r.findall(f"{{{A}}}solidFill"): r.remove(c)
                                sf = etree.SubElement(r, f"{{{A}}}solidFill"); r.remove(sf); r.insert(0, sf); etree.SubElement(sf, f"{{{A}}}srgbClr").set("val", "FFFFFF")
        n += 1
        for tag, base in (("colId", 20000), ("rowId", 10000)):
            els = list(sh.table._tbl.iter(f"{{{A16}}}{tag}"))
            if len({e.get("val") for e in els}) != len(els):
                for i, e in enumerate(els): e.set("val", str(base + i))
print("표", n)
for idx, sl in enumerate(prs.slides, 1):
    for s in sl.shapes:
        if "Slide Number" in s.name and s.has_text_frame and s.text_frame.text.strip():
            rs = list(s._element.iter(f"{{{A}}}t"))
            if rs: rs[0].text = str(idx)
prs.save(sys.argv[2]); print("저장", len(prs.slides))
