import base64
import io
import json
import os
import secrets
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import quote

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from PIL import Image

from . import db

for _l in (db.ROOT / ".env").read_text("utf-8").splitlines() if (db.ROOT / ".env").exists() else []:
    if "=" in _l and not _l.lstrip().startswith("#"):
        _k, _v = _l.split("=", 1)
        if _v.strip():
            os.environ.setdefault(_k.strip(), _v.strip())

from . import auth, jobs  # noqa: E402
from .export import out  # noqa: E402
from .llm import router  # noqa: E402
from .llm.providers import LLMError  # noqa: E402
from .pipeline import generate, other, types  # noqa: E402

@asynccontextmanager
async def _life(_):
    db.init()
    jobs.start()
    out.warm()
    yield
    out.close()


app = FastAPI(lifespan=_life, title="국어 변형 문제 출제 시스템", docs_url=None, redoc_url=None, openapi_url=None)
U = Depends(auth.user)
Image.MAX_IMAGE_PIXELS = 60_000_000


@app.exception_handler(LLMError)
async def _llm(_, e):
    return JSONResponse({"detail": str(e)}, 502)


# ---------- 로그인 ----------
@app.post("/api/login")
def login(resp: Response, b: dict = Body()):
    resp.set_cookie("sid", auth.login(str(b.get("login", "")), str(b.get("pw", ""))), httponly=True, samesite="lax", max_age=auth.TTL)
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, resp: Response):
    auth.logout(request.cookies.get("sid", ""))
    resp.delete_cookie("sid")
    return {"ok": True}


@app.get("/api/me")
def me(u=U):
    name = router.profile_name()
    return {"user": u, "academy": out.academy(), "profile": name,
            "profiles": {k: {"label": v["label"], "missing": router.missing_keys(k),
                             "models": {r: v[r]["model"] for r in ("ocr", "plan", "generate", "verify", "material")}}
                         for k, v in router.CFG["profiles"].items()},
            "schools": db.rows("SELECT * FROM schools ORDER BY name"), "types": list(types.TYPES)}


@app.put("/api/settings")
def settings(b: dict = Body(), u=U):
    if u["role"] != "원장":
        raise HTTPException(403, "설정은 원장만 바꿀 수 있습니다.")
    if b.get("profile"):
        if b["profile"] not in router.CFG["profiles"]:
            raise HTTPException(400, "없는 구성입니다.")
        miss = router.missing_keys(b["profile"])
        if miss:
            raise HTTPException(400, f"{', '.join(miss)} 키가 없어 이 구성을 쓸 수 없습니다. .env에 넣고 서버를 다시 시작하세요.")
    for k in ("profile", "academy"):
        if b.get(k):
            db.run("INSERT OR REPLACE INTO settings VALUES(?,?)", k, str(b[k]))
    return {"ok": True}


@app.get("/api/usage")
def usage(u=U):
    return {"by_model": db.rows("""SELECT model, COUNT(*) calls, SUM(in_tok) i, SUM(out_tok) o, SUM(ms) ms, SUM(krw) krw FROM usage
                                   GROUP BY model"""),
            "by_role": db.rows("SELECT role, COUNT(*) calls, SUM(in_tok) i, SUM(out_tok) o, SUM(ms) ms, SUM(krw) krw FROM usage GROUP BY role")}


# ---------- 학교 ----------
@app.post("/api/schools")
def add_school(b: dict = Body(), u=U):
    n = str(b.get("name", "")).strip()
    if not n or db.one("SELECT 1 x FROM schools WHERE name=?", n):
        raise HTTPException(400, "학교 이름이 비었거나 이미 있습니다.")
    return {"id": db.insert("schools", name=n)}


@app.put("/api/schools/{id}")
def put_school(id: int, b: dict = Body(), u=U):
    db.update("schools", id, style_guide=str(b.get("style_guide", "")))
    return {"ok": True}


@app.post("/api/trend")
def trend(b: dict = Body(), u=U):
    if len(b.get("text", "")) < 100:
        raise HTTPException(400, "기출 시험지 글을 100자 이상 넣으세요.")
    return {"guide": other.trend(b["text"][:9000])}


# ---------- 지문 ----------
def read_image(data: bytes):
    if len(data) > 15_000_000:
        raise HTTPException(400, "이미지는 15MB까지 넣을 수 있습니다.")
    try:
        im = Image.open(io.BytesIO(data)).convert("RGB")
    except Exception:
        raise HTTPException(400, "이미지를 읽지 못했습니다.")
    return im


def png(im):
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


@app.post("/api/ocr")
def ocr(file: UploadFile, u=U):
    im = read_image(file.file.read())
    im.thumbnail((1600, 2200))
    if router.profile()["ocr"]["provider"] != "ollama":
        return {"text": other.ocr(png(im)), "doubts": []}
    text, doubts = other.ocr_twice(png(im), png(im.resize((int(im.width * 1.3), int(im.height * 1.3)))))
    return {"text": text, "doubts": doubts}


@app.post("/api/passages")
def add_passage(b: dict = Body(), u=U):
    text = other.tidy(str(b.get("text", "")))
    if len(text) < 20:
        raise HTTPException(400, "지문이 너무 짧습니다.")
    kind = b.get("kind") if b.get("kind") in ("독서", "문학") else "독서"
    pid = db.insert("passages", title=str(b.get("title") or text[:18]).strip(), author=str(b.get("author", "")).strip(),
                    kind=kind, text=text, created_by=u["id"])
    for f in b.get("figures", []):
        im = read_image(base64.b64decode(f["data"].split(",")[-1]))
        name = secrets.token_hex(12) + ".png"
        (db.FIG / name).write_bytes(png(im))
        db.insert("figures", passage_id=pid, file=name, caption=str(f.get("caption", "")))
    return {"id": pid}


@app.get("/api/passages")
def passages(u=U):
    return db.rows("""SELECT p.*, (SELECT COUNT(*) FROM items WHERE passage_id=p.id) n,
                      (SELECT COUNT(*) FROM figures WHERE passage_id=p.id) figs FROM passages p ORDER BY id DESC""")


@app.get("/api/figures/{id}")
def figure(id: int, u=U):
    f = db.one("SELECT * FROM figures WHERE id=?", id)
    if not f:
        raise HTTPException(404)
    return FileResponse(db.FIG / f["file"])


# ---------- 문항 세트 ----------
@app.post("/api/sets")
def add_set(b: dict = Body(), u=U):
    blocks = [{"passage_id": int(x["passage_id"]), "counts": {k: max(0, min(10, int(x["counts"].get(k, 0)))) for k in "상중하"}}
              for x in b.get("blocks", [])]
    n = sum(sum(x["counts"].values()) for x in blocks)
    if not n:
        raise HTTPException(400, "문항 수를 하나 이상 넣으세요.")
    if n > 60:
        raise HTTPException(400, "한 번에 60문항까지 만들 수 있습니다.")
    if not db.one("SELECT 1 x FROM schools WHERE id=?", b.get("school_id")):
        raise HTTPException(400, "학교를 고르세요.")
    sid = db.insert("sets", title=str(b.get("title") or "변형 문제"), school_id=b["school_id"], grade=int(b["grade"]),
                    profile=router.profile_name(), params={"blocks": blocks, "mix": int(b.get("mix", 0))}, created_by=u["id"])
    return {"id": sid, "job": jobs.submit("generate", u["id"], lambda j: generate.generate_set(j, sid, u["id"]))}


@app.get("/api/jobs/{id}")
def job(id: int, u=U):
    return db.one("SELECT * FROM jobs WHERE id=?", id) or {}


@app.get("/api/sets")
def sets(u=U):
    return db.rows("""SELECT s.*, sc.name school, (SELECT COUNT(*) FROM set_items WHERE set_id=s.id) n,
                      (SELECT COUNT(*) FROM set_items WHERE set_id=s.id AND included=1) inc FROM sets s
                      LEFT JOIN schools sc ON sc.id=s.school_id ORDER BY s.id DESC""")


ITEM = """SELECT i.*, p.title passage, p.kind, sc.name school, us.name editor FROM items i JOIN passages p ON p.id=i.passage_id
          LEFT JOIN schools sc ON sc.id=i.school_id LEFT JOIN users us ON us.id=i.updated_by"""


def set_view(id):
    s = db.one("SELECT s.*, sc.name school FROM sets s LEFT JOIN schools sc ON sc.id=s.school_id WHERE s.id=?", id)
    if not s:
        raise HTTPException(404, "없는 세트입니다.")
    its = []
    for si in db.rows("SELECT * FROM set_items WHERE set_id=? ORDER BY pos", id):
        it = db.one(ITEM + " WHERE i.id=?", si["item_id"])
        its.append({**out.apply_perm(it, si["perm"]), "included": si["included"], "perm": si["perm"]})
    return s, its


@app.get("/api/sets/{id}")
def get_set(id: int, u=U):
    s, its = set_view(id)
    return {"set": s, "items": its}


@app.put("/api/sets/{id}/include")
def include(id: int, b: dict = Body(), u=U):
    db.run("UPDATE set_items SET included=? WHERE set_id=? AND item_id=?", int(bool(b["included"])), id, b["item_id"])
    return get_set(id, u)


@app.post("/api/sets/{id}/rebalance")
def rebalance(id: int, u=U):
    generate.rebalance(id)
    return get_set(id, u)


@app.post("/api/sets/{id}/add")
def add_items(id: int, b: dict = Body(), u=U):
    pos = db.one("SELECT COALESCE(MAX(pos),-1)+1 p FROM set_items WHERE set_id=?", id)["p"]
    have = {x["item_id"] for x in db.rows("SELECT item_id FROM set_items WHERE set_id=?", id)}
    for k in b["item_ids"]:
        if k not in have:
            db.insert("set_items", set_id=id, item_id=int(k), pos=pos, included=1, perm=[0, 1, 2, 3, 4])
            pos += 1
    return get_set(id, u)


@app.post("/api/sets/{id}/bank")
def to_bank(id: int, u=U):
    db.run("UPDATE items SET bank=1 WHERE id IN (SELECT item_id FROM set_items WHERE set_id=? AND included=1)", id)
    return {"n": db.one("SELECT COUNT(*) n FROM set_items WHERE set_id=? AND included=1", id)["n"]}


def send(data, name, mime, inline=True):
    return Response(data, media_type=mime, headers={
        "Content-Disposition": f"{'inline' if inline else 'attachment'}; filename*=UTF-8''{quote(name)}"})


@app.get("/api/sets/{id}/pdf")
def set_pdf(id: int, u=U):
    s, its = set_view(id)
    its = [i for i in its if i["included"]]
    if not its:
        raise HTTPException(400, "인쇄할 문항이 없습니다.")
    return send(out.exam_pdf(s["title"], s["school"], s["grade"], its), s["title"] + ".pdf", "application/pdf")


# ---------- 문제 은행 ----------
@app.get("/api/bank")
def bank(school: int = 0, grade: int = 0, difficulty: str = "", type: str = "", source: str = "", q: str = "", u=U):
    w, a = ["i.bank=1"], []
    for col, v in (("school_id", school), ("grade", grade), ("difficulty", difficulty), ("type", type), ("source", source)):
        if v:
            w.append(f"i.{col}=?")
            a.append(v)
    if q:
        w.append("(i.stem LIKE ? OR i.choices LIKE ? OR p.title LIKE ? OR p.text LIKE ?)")
        a += [f"%{q}%"] * 4
    return db.rows(ITEM + " WHERE " + " AND ".join(w) + " ORDER BY i.id DESC LIMIT 300", *a)


@app.get("/api/bank/pdf")
def bank_pdf(ids: str, title: str = "문제 은행 모음", u=U):
    its = [db.one(ITEM + " WHERE i.id=?", int(x)) for x in ids.split(",") if x.isdigit()][:100]
    its = [i for i in its if i]
    if not its:
        raise HTTPException(400, "문항을 고르세요.")
    schools = {i["school"] for i in its}
    return send(out.exam_pdf(title, (schools.pop() if len(schools) == 1 else "") or "", its[0]["grade"], its), title + ".pdf", "application/pdf")


@app.put("/api/items/{id}")
def put_item(id: int, b: dict = Body(), u=U):
    """화면에 보이는 선지 순서(perm)로 들어온 수정을 원래 순서로 되돌려 저장한다. version이 다르면 다른 선생님이 먼저 고친 것이다."""
    it = db.one("SELECT * FROM items WHERE id=?", id)
    if not it:
        raise HTTPException(404)
    ch, perm, ans = b["choices"], b.get("perm") or [0, 1, 2, 3, 4], int(b["answer"])
    if len(ch) != 5 or any(not str(c).strip() for c in ch) or ans not in range(5) or sorted(perm) != [0, 1, 2, 3, 4]:
        raise HTTPException(400, "선지 5개와 정답을 확인하세요.")
    raw, notes = [""] * 5, [""] * 5
    vn = (b.get("notes") or []) + [""] * 5
    for shown, orig in enumerate(perm):
        raw[orig], notes[orig] = str(ch[shown]).strip(), str(vn[shown])
    with db.db() as c:
        n = c.execute("""UPDATE items SET stem=?,bogi=?,choices=?,notes=?,answer=?,explanation=?,difficulty=?,type=?,status='ok',
                         version=version+1,updated_by=?,updated_at=datetime('now','localtime') WHERE id=? AND version=?""",
                      (b["stem"], b.get("bogi", ""), json.dumps(raw, ensure_ascii=False), json.dumps(notes, ensure_ascii=False), perm[ans],
                       b["explanation"], b.get("difficulty", it["difficulty"]), b.get("type", it["type"]), u["id"], id, b["version"])).rowcount
    if not n:
        raise HTTPException(409, "다른 선생님이 먼저 수정했습니다. 새로 고친 뒤 다시 수정하세요.")
    return {"ok": True}


@app.delete("/api/bank/{id}")
def unbank(id: int, u=U):
    db.update("items", id, bank=0)
    return {"ok": True}


@app.post("/api/past/parse")
def past_parse(b: dict = Body(), u=U):
    return {"items": other.parse_past(b["text"][:9000])}


@app.post("/api/past")
def past_save(b: dict = Body(), u=U):
    pid = add_passage(b["passage"], u)["id"]
    n = 0
    for x in b["items"]:
        if len(x.get("choices", [])) != 5 or int(x.get("answer", 0)) not in range(1, 6):
            raise HTTPException(400, "모든 문항에 선지 5개와 정답(1~5)이 있어야 합니다.")
    for x in b["items"]:
        db.insert("items", passage_id=pid, school_id=b.get("school_id") or None, grade=int(b["grade"]), difficulty=x.get("difficulty") or "중",
                  type=x.get("type") or "내용 일치", source="기출", stem=x["stem"], polarity="", bogi=x.get("bogi", ""), choices=x["choices"],
                  notes=[""] * 5, answer=int(x["answer"]) - 1, explanation=x.get("explanation", ""), status="ok", bank=1, updated_by=u["id"])
        n += 1
    return {"n": n}


# ---------- 수업 자료 ----------
@app.post("/api/materials")
def add_material(b: dict = Body(), u=U):
    p = db.one("SELECT * FROM passages WHERE id=?", b["passage_id"])
    if not p:
        raise HTTPException(404)
    prof = router.profile_name()

    def work(j):
        m = other.material(j, p, prof)
        return {"id": db.insert("materials", passage_id=p["id"], content=m, profile=prof, created_by=u["id"])}
    return {"job": jobs.submit("material", u["id"], work)}


@app.get("/api/materials")
def materials(u=U):
    return db.rows("SELECT m.id,m.created_at,m.profile,p.title,p.author,p.kind FROM materials m JOIN passages p ON p.id=m.passage_id ORDER BY m.id DESC")


@app.get("/api/materials/{id}")
def get_material(id: int, u=U):
    return db.one("SELECT m.*,p.title,p.author,p.kind FROM materials m JOIN passages p ON p.id=m.passage_id WHERE m.id=?", id)


@app.put("/api/materials/{id}")
def put_material(id: int, b: dict = Body(), u=U):
    db.update("materials", id, content=b["content"])
    return {"ok": True}


@app.get("/api/materials/{id}/{who}.{ext}")
def material_file(id: int, who: str, ext: str, u=U):
    m = db.one("SELECT * FROM materials WHERE id=?", id)
    if not m or who not in ("teacher", "student") or ext not in ("pdf", "docx"):
        raise HTTPException(404)
    p = db.one("SELECT * FROM passages WHERE id=?", m["passage_id"])
    t = who == "teacher"
    name = f"{p['title']}_{'교사용' if t else '학생용'}.{ext}"
    if ext == "pdf":
        return send(out.material_pdf(p, m["content"], t), name, "application/pdf")
    return send(out.material_docx(p, m["content"], t), name,
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document", False)


app.mount("/", StaticFiles(directory=Path(db.ROOT) / "web", html=True))
