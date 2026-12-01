"""PDF(크롬 인쇄 엔진)와 워드 출력"""
import html
import io
import os
import re
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from docx import Document
from docx.oxml.ns import qn
from docx.shared import Mm, Pt
from jinja2 import Environment, FileSystemLoader
from markupsafe import Markup
from playwright.sync_api import sync_playwright

from .. import db
from ..pipeline.other import sections
from ..llm.providers import b64, media_type

MARKS = "①②③④⑤"
env = Environment(loader=FileSystemLoader(Path(__file__).parent.parent / "templates"), autoescape=True)


def academy():
    r = db.one("SELECT value FROM settings WHERE key='academy'")
    return r["value"] if r else os.environ.get("ACADEMY_NAME", "우리국어학원")


def to_pdf(markup, head):
    h = ("<div style='width:100%;padding:0 14mm;font:8.5px \"Malgun Gothic\";display:flex;justify-content:space-between'>"
         f"<b>{html.escape(academy())}</b><span>{html.escape(head)}</span></div>")
    f = ("<div style='width:100%;text-align:center;font:8.5px \"Malgun Gothic\"'>"
         "<span class='pageNumber'></span> / <span class='totalPages'></span></div>")
    return _pool.submit(_print, markup, h, f).result(timeout=120)


# 크롬은 전용 스레드 하나에서 계속 띄워 두고 재사용한다(매번 띄우면 10초 이상 더 걸린다).
_pool = ThreadPoolExecutor(1)
_state = {}


def _page():
    if "page" in _state and _state["browser"].is_connected() and not _state["page"].is_closed():
        return _state["page"]
    if "pw" not in _state:
        _state["pw"] = sync_playwright().start()
    err = None
    for ch in ("chrome", "msedge"):
        try:
            _state["browser"] = _state["pw"].chromium.launch(channel=ch)
            _state["page"] = _state["browser"].new_page()
            return _state["page"]
        except Exception as e:
            err = e
    raise RuntimeError(f"PDF를 만들 크롬이나 엣지를 찾지 못했습니다: {err}")


def _print(markup, h, f):
    pg = _page()
    pg.set_content(markup, wait_until="load")
    return pg.pdf(format="A4", print_background=True, display_header_footer=True, header_template=h, footer_template=f,
                  margin={"top": "19mm", "bottom": "16mm", "left": "14mm", "right": "14mm"})


def warm():
    _pool.submit(_page)


def close():
    """드라이버를 멈추면 크롬도 함께 끝난다. 오래 걸려도 서버 종료를 막지 않는다."""
    def f():
        pw = _state.pop("pw", None)
        _state.clear()
        if pw:
            pw.stop()
    try:
        _pool.submit(f).result(timeout=20)
    except TimeoutError:
        pass


def fig_src(f):
    b = (db.FIG / f["file"]).read_bytes()
    return Markup(f"data:{media_type(b)};base64,{b64(b)}")


def apply_perm(it, perm):
    it["choices"] = [it["choices"][k] for k in perm]
    notes = (it["notes"] or []) + [""] * 5
    it["notes"] = [notes[k] for k in perm]
    it["answer"] = perm.index(it["answer"])
    return it


def exam_html(title, school, grade, items):
    """items: perm이 적용된 문항 목록. 지문별로 묶고 1번부터 번호를 매긴다."""
    order, by = [], {}
    for it in items:
        if it["passage_id"] not in by:
            order.append(it["passage_id"])
            by[it["passage_id"]] = []
        by[it["passage_id"]].append(it)
    no, groups, flat = 1, [], []
    for pid in order:
        p = db.one("SELECT * FROM passages WHERE id=?", pid)
        for it in by[pid]:
            it["no"] = no
            no += 1
            flat.append(it)
        a, z = by[pid][0]["no"], by[pid][-1]["no"]
        figs = [{"src": fig_src(f), "caption": f["caption"]} for f in db.rows("SELECT * FROM figures WHERE passage_id=?", pid)]
        verse = p["kind"] == "문학" and max(len(x) for x in p["text"].splitlines() or [""]) < 40
        groups.append({"range": f"{a}" if a == z else f"{a}~{z}", "verse": verse, "figures": figs, "items": by[pid],
                       "paras": sections(p) if verse else [x.strip() for x in p["text"].splitlines() if x.strip()],
                       "credit": (f"{p['author']}, 「{p['title']}」" if p["author"] else "")})
    rows = [flat[i:i + 10] for i in range(0, len(flat), 10)]
    return env.get_template("exam.html").render(title=title, school=school, grade=grade, groups=groups, rows=rows, marks=MARKS)


def exam_pdf(title, school, grade, items):
    return to_pdf(exam_html(title, school, grade, items), f"{school} {grade}학년")


def blanked(s, teacher):
    t = html.escape(s["explain"])
    for k in s["keywords"]:
        k = html.escape(k)
        t = re.sub(re.escape(k), f"<b style='display:inline'>{k}</b>" if teacher else "<span class='blank'></span>", t, count=1)
    return Markup(t)


def material_html(p, m, teacher):
    m = {**m, "sections": [{**s, "html": blanked(s, teacher)} for s in m["sections"]]}
    return env.get_template("material.html").render(title=p["title"], author=p["author"], kind=p["kind"], m=m, teacher=teacher)


def material_pdf(p, m, teacher):
    return to_pdf(material_html(p, m, teacher), f"{p['title']} · {'교사용' if teacher else '학생용'}")


def material_docx(p, m, teacher):
    doc = Document()
    s = doc.sections[0]
    s.page_width, s.page_height = Mm(210), Mm(297)
    s.left_margin = s.right_margin = Mm(18)
    s.top_margin = s.bottom_margin = Mm(18)
    for name in ("Normal", "Title", "Heading 1"):
        st = doc.styles[name]
        st.font.name = "맑은 고딕"
        st.element.get_or_add_rPr().get_or_add_rFonts().set(qn("w:eastAsia"), "맑은 고딕")
    doc.styles["Normal"].font.size = Pt(10.5)
    s.header.paragraphs[0].text = f"{academy()}\t\t{'교사용' if teacher else '학생용'}"
    doc.add_heading(p["title"], 0)
    doc.add_paragraph(" · ".join(x for x in (p["author"], m["genre"]) if x) + ("" if teacher else "        이름: ______________"))
    line = "_" * 62
    doc.add_heading("주제" if p["kind"] == "문학" else "중심 내용", 1)
    doc.add_paragraph(m["theme"] if teacher else line)
    doc.add_heading("개관", 1)
    doc.add_paragraph(m["overview"])
    for f in m["features"]:
        doc.add_paragraph(f, style="List Bullet")
    doc.add_heading("단락별 분석", 1)
    t = doc.add_table(rows=0, cols=2)
    t.style = "Table Grid"
    for i, x in enumerate(m["sections"], 1):
        c = t.add_row().cells
        c[0].text = x["quote"]
        c[1].paragraphs[0].add_run(f"{i}. {x['heading']}").bold = True
        body = c[1].add_paragraph()
        pat = "|".join(re.escape(k) for k in x["keywords"])
        seen = set()
        for part in (re.split(f"({pat})", x["explain"]) if pat else [x["explain"]]):
            if part in x["keywords"] and part not in seen:
                seen.add(part)
                body.add_run(part if teacher else "____________").bold = True
            else:
                body.add_run(part)
    if m["vocab"]:
        doc.add_heading("어휘", 1)
        t = doc.add_table(rows=0, cols=2)
        t.style = "Table Grid"
        for v in m["vocab"]:
            c = t.add_row().cells
            c[0].text, c[1].text = v["word"], v["meaning"] if teacher else ""
    if teacher:
        doc.add_heading("출제 포인트", 1)
        for x in m["points"]:
            doc.add_paragraph(x, style="List Bullet")
    doc.add_heading("확인 문제", 1)
    for x in m["questions"]:
        doc.add_paragraph(x["q"], style="List Number")
        doc.add_paragraph("답: " + x["a"] if teacher else line + "\n" + line)
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()
