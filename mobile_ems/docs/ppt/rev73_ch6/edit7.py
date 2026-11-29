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


def rows5(sl, items): table(sl, [["번호", "내용"]] + [[f"{i:02d}", t] for i, t in enumerate(items, 1)])
def pic(anchor, tag, ttl, sub, img, cap, rows, et, ec):
    n = dup(find("6-9.  6단계")); head(n, tag + "  " + ttl, sub); setpic(n, img); setshape(shape(n, "그림 설명"), cap + "  (개념도 및 AI 생성)"); rows5(n, rows)
    setshape(shape(n, "강조 제목"), et); setshape(shape(n, "강조 내용"), ec); after(find(anchor), n); return n
# 전압 강하 문구
SUB = {
 "기존 표는접속 여장·커넥터저항미포함.240mm²×2/상,유효200m에여장16m를더하면단순비례약3.69%로간선목표3.5%초과.630A·유효200m설계목표를유지하려면단면적·병렬가닥또는급전구성을보완하고실제길이로재계산.":
 "간선은 구리 240mm² × 2 가닥. 환망 구간을 25m 로 정해 여장을 포함한 전류 경로가 200m, 630A 에서 약 3.42% 로 간선 목표 3.5% 이내(6-13D). 커넥터 저항은 미포함이므로 시제품에서 실측해 재계산.",
 "한쪽 급전·말단 집중부하 조건의 기존 계산. 구리240mm²×2/상,간선3.5%,분기40m 가정. Rev74 릴 구성은 유효200m 외 여장16m와 접속부 저항을 추가하므로, 실제 길이로 전압강하를 재계산한 뒤 반경을 확정. 운송은 컨테이너형으로 통일.":
 "한쪽 급전, 말단 집중 부하 조건의 계산. 구리 240mm² × 2 가닥, 간선 3.5%, 분기 40m 가정. 릴 구성은 구간 25m × 8 로 여장을 포함한 전류 경로 200m, 유효 둘레 184m, 최대 전개 반경 약 99m(6-13D). 접속부 저항은 시제품 실측으로 확인.",
 "※ 용량은 기하 계산이며 반복 권취, 유로 및 커넥터 포켓을 검증한 값이 아님. 630A 및 유효 200m를 유지하려면 전압강하 보완 설계를 먼저 승인.":
 "※ 용량은 기하 계산이며 반복 권취, 유로 및 커넥터 포켓을 검증한 값이 아님. 전압 강하는 구간 25m 적용으로 630A 에서 약 3.42%(6-13D).",
 "전압강하 경고": "전압 강하 확인",
}
hit = {a: 0 for a in SUB}
for sl in prs.slides:
    for p in sl._element.iter(f"{{{A}}}p"):
        t = ptext(p)
        if t in SUB: setp(p, SUB[t]); hit[t] += 1
print("문구", hit.values())
# 새 구조 그림 교체
s = find("6-3A."); setpic(s, "t_in1.png"); setshape(shape(s, "그림 설명"), "1호 내부 구획: 옆벽을 걷어 낸 절단면. 수전 케이블 릴 2대(빨강, 검정)와 전원 인입선 릴  (개념도 및 AI 생성)")
rows5(s, ["전방: 제어반, 건조형 보호구 및 검사기 수납함", "수전 구획: 22.9kV 케이블 릴 2대(빨강 1, 검정 1)", "인입 구획: 전원 종류 및 차량 번호별 전동 릴", "후방: 케이블 보호대와 롤러 받침 수납", "릴은 모두 고정식. 긴 측면을 열어 풀고 감음"])
s = find("6-5.  2단계"); setpic(s, "t_site.png"); setshape(shape(s, "그림 설명"), "배치 모습: 1호는 긴 측면을 열고 2호는 후방 문을 열어 대차를 하차  (개념도 및 AI 생성)")
rows5(s, ["01은 수전점 및 전원차량 접근 경로에 배치", "02는 환망 중심에 배치. 후방 문 앞 6m 이상 확보", "01은 긴 측면, 02는 후방 문 쪽에 작업 구역 설정", "받침, 수평 및 고정 상태를 확인한 뒤 문 개방", "HV 구역과 보행 및 차량 구역은 별도 차단"])
setshape(shape(s, "강조 내용"), "2호 후방은 문 개방, 경사판, 호이스트 신축 레일 약 1m, 대차 길이와 선회 공간을 더해 6m 이상(가정). 수치는 현장 승인 후 적용.")
# 추가 그림 쪽
pic("6-3G.", "6-3H.", "대차 외형과 구성", "폭이 넓고 낮은 궤도 대차 한 가지 형식. 카세트를 낮게 싣고 주행 방향으로 풀고 감음", "t_agv.png", "대차 외형: 빈 적재면의 위치 핀, 구동 전동기와 이음쇠, 안내 롤러와 세척 솔",
 ["적재면: 위치 핀 4곳과 모서리 잠금 손잡이", "한쪽 끝: 릴 구동 전동기와 축 이음쇠", "가장자리: 9가닥 안내 롤러와 세척 솔", "좌우 궤도 1줄씩. 폭 2.10m, 길이 1.25m(가정)", "펜던트 조작, 비상정지 2곳 이상"],
 "치수의 근거", "폭은 카세트 길이 2.20m 와 문 개구 2.34m 에 맞춤. 길이는 2호 후방 보관 구역 1.30m 에 맞춤(6-3F).")
pic("6-16A.", "6-16B.", "수납 모습", "보호구, 검사기, 공구를 지정 자리에 고정해 함께 운송", "t_store.png", "수납 모습: 건조함의 보호구, 완충 선반의 검사기, 하단 서랍의 압착 공구와 예비품",
 ["건조함: 절연 장갑, 절연화, 보안면, 안전모", "완충 선반: 절연저항계, 접지저항계, 상회전계, 열화상기", "하단 서랍: 압착 공구, 다이스, 토크렌치, 예비 캡", "저부함: 접지봉, 접지선, 표지와 차단띠", "소화기와 구급함은 문 옆 바깥쪽에 배치"],
 "수납 원칙", "모든 품목은 띠나 완충재로 고정하고 자리마다 이름표 부착. 수량은 작업 인원과 회로 수로 확정(6-16).")
pic("6-17.", "6-17A.", "안전 장치 모습", "호이스트와 대차 작업에 쓰는 조작기와 정지 장치", "t_safe.png", "안전 장치: 유지조작식 펜던트, 문틀의 비상정지와 경광등, 호이스트 하중 표시",
 ["유지조작식 펜던트: 손을 떼면 즉시 정지", "비상정지: 문틀, 펜던트, 대차 2곳 이상", "경광등: 호이스트와 대차 동작 중 점등", "문 위치 감지: 문이 고정되지 않으면 호이스트 잠김", "하중 표시와 끝단 정지 스위치"],
 "작업 구역", "하중 아래 진입 금지. 조작자와 신호수를 분리하고 작업 구역을 차단띠로 표시.")
pic("5-15.", "5-15A.", "케이블과 커넥터 제작 모습", "간선 240mm² 단심 케이블의 단면, 압착 접속, 색 고리로 구분한 단극 커넥터", "t_cable.png", "제작 모습: 케이블 단면, 유압 압착, 색 고리를 단 단극 커넥터 완성품",
 ["단면: 가는 구리 소선을 꼰 도체, 절연, 외피", "압착: 유압 공구와 규격 다이스로 2회 이상", "색 고리: 상선 3색, 중성선 청색, 접지선 녹황", "체결 토크는 제조사 값으로 관리", "제작 후 도통과 절연저항 검사 기록"],
 "확인 필요", "커넥터 품번과 압착 규격은 미정. 도체 굵기, 피복 외경과의 호환을 제조사 자료로 확인 후 확정.")
pic("6-15.", "6-15A.", "운용 중 점검 모습", "통전 중 접속부 온도와 상태를 주기적으로 확인", "t_ops.png", "운용 중 점검: 열화상기로 커넥터 온도를 보고 TPCS 화면과 대조. 통로 횡단부는 보호대 설치",
 ["열화상기로 커넥터와 단자 온도 확인", "가닥 사이 온도 차가 크면 접속 불량 의심", "TPCS 화면의 전류, 전압과 현장 상태 대조", "차량 통로 횡단부 보호대와 케이블 외피 확인", "이상 발견 시 해당 구간 우회 후 정비"],
 "점검 주기", "설치 직후, 부하 투입 후, 이후 정해진 주기로 점검. 주기와 온도 기준은 시제품 시험으로 확정.")
prs.save(sys.argv[2]); print("저장", len(prs.slides))
