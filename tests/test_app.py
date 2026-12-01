import io
import json
import threading
import time
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfReader

from app import auth, db
from app.llm import providers, router
from app.main import app
from app.pipeline import generate, rules
from app.pipeline.types import NEG, POS

TEXT = ("도시 열섬은 도심의 기온이 주변 교외보다 높게 나타나는 현상이다. 저장된 열은 해가 진 뒤에 천천히 방출된다. "
        "건물은 바람의 속도를 늦추어 더운 공기가 흩어지는 것을 방해한다.")


# ---------- 규칙 ----------
@pytest.mark.parametrize("n", [5, 7, 12, 30])
def test_balanced(n):
    for _ in range(30):
        a = rules.balanced(n)
        c = Counter(a)
        assert max(c.values()) - min(c.get(i, 0) for i in range(5)) <= 1


def test_perm_places_answer():
    for a in range(5):
        for t in range(5):
            p = rules.perm_for(a, t)
            assert sorted(p) == list(range(5)) and p[t] == a


def test_quote_must_exist():
    assert rules.quoted_in("저장된 열은 해가 진 뒤에 천천히 방출된다.", TEXT)
    assert not rules.quoted_in("저장된 열은 해가 뜨면 곧바로 모두 사라지고 만다.", TEXT)


def item(**k):
    return {"stem": "윗글의 내용과 일치하지 않는 것은?", "polarity": NEG, "bogi": "", "answer": 0, "evidence": "저장된 열은 해가 진 뒤에 천천히 방출된다.",
            "explanation": "저장된 열은 해가 진 뒤에 방출되므로 어긋난다.", "notes": [""] * 5,
            "choices": ["저장된 열은 해가 뜨기 전에 모두 사라진다.", "도심의 기온은 교외의 기온보다 높게 나타난다.", "건물은 바람의 속도를 늦추는 역할을 한다.",
                        "저장된 열은 밤이 되면 천천히 방출된다.", "건물은 더운 공기가 흩어지는 것을 막는다."], **k}


def test_choice_checks():
    assert rules.check(item(), TEXT) == []
    it = item()
    it["choices"][2] = it["choices"][1]
    assert 2 in rules.check_choices(it, TEXT)
    it = item()
    it["choices"][3] = "‘없는 구절 인용’은 화자의 태도를 드러낸다."
    assert 3 in rules.check_choices(it, TEXT)
    assert any("해설" in e for e in rules.check(item(explanation="정답은 ③이므로 다른 것은 모두 옳지 않다."), TEXT))


def test_neutral_explanation():
    for t in ("정답인 3번 선지는 지문과 어긋난다.", "정답인 5 번 선지는 지문과 반대이다."):
        assert not rules.NUM.search(generate.neutral(t))


@pytest.mark.parametrize("a,b", [("화자는 슬퍼합니다.", "화자는 슬퍼한다."), ("꽃이 놓여 있습니다.", "꽃이 놓여 있다."), ("밝은 지붕이 유리합니다", "밝은 지붕이 유리하다"),
                                 ("현상입니다.", "현상이다."), ("값이 높습니다.", "값이 높습니다.")])
def test_plain_style(a, b):
    assert rules.plain(a) == b


def judge(*v):
    return {"judgments": [{"reason": "r", "verdict": x} for x in v]}


CASES = [
    (NEG, ("틀림", "맞음", "맞음", "맞음", "맞음"), True),
    (NEG, ("맞음", "맞음", "맞음", "맞음", "맞음"), False),          # 정답 없음
    (NEG, ("틀림", "틀림", "맞음", "맞음", "맞음"), False),          # 복수 정답
    (NEG, ("틀림", "판단 불가", "맞음", "맞음", "맞음"), False),
    (POS, ("맞음", "틀림", "틀림", "판단 불가", "틀림"), True),
    (POS, ("맞음", "맞음", "틀림", "틀림", "틀림"), False),
]


def test_second_round_catches(monkeypatch):
    seq = [judge("틀림", "맞음", "맞음", "맞음", "맞음"), judge(*["맞음"] * 5)]
    monkeypatch.setattr(router, "call_json", lambda *a, **k: seq.pop(0))
    ok, bad, _ = generate.blind_solve({"title": "t", "text": TEXT}, item(), "local", None)
    assert not ok and list(bad) == [0]


@pytest.mark.parametrize("pol,verdicts,ok", CASES)
def test_blind_solve(monkeypatch, pol, verdicts, ok):
    monkeypatch.setattr(router, "call_json", lambda *a, **k: judge(*verdicts))
    assert generate.solve_once({"title": "t", "text": TEXT}, item(polarity=pol), "local", None)[0] is ok


# ---------- 파이프라인: 오류 문항은 다시 만들고, 끝내 안 되면 인쇄에서 뺀다 ----------
def fake_llm(bad_first):
    state = {"judged": 0}

    def call_json(role, system, user, schema, **k):
        props = schema["properties"]
        if "items" in props:
            n = props["items"]["minItems"]
            return {"items": [{"type": "내용 일치", "focus": "열"}] * n}
        if "answer" in props:
            c = item()["choices"]
            return {"bogi": "가상의 도시에서 밤에 기온을 재어 교외의 기온과 비교한 상황을 살펴보았다.", "evidence": item()["evidence"], "answer": {"text": c[0], "why": "w"},
                    "wrongs": [{"text": x, "why": "w"} for x in c[1:]], "explanation": item()["explanation"]}
        if "fixed" in props:
            return {"fixed": [{"text": "저장된 열은 아침이 되어야 방출되기 시작한다.", "why": "w"}] * props["fixed"]["minItems"]}
        if "judgments" in props:
            state["judged"] += 1
            if state["judged"] <= bad_first:
                return judge("맞음", "틀림", "맞음", "틀림", "맞음")
            neg = "윗글의 내용과 일치하지 않는" in user or "적절하지 않은" in user
            lines = [x for x in user.splitlines() if x[:2] in ("1)", "2)", "3)", "4)", "5)")]
            isans = ["사라진다" in x or "아침이" in x for x in lines]
            return judge(*["틀림" if a == neg else "맞음" for a in isans]) if neg else judge(*["맞음" if a else "틀림" for a in isans])
        return {"wrong_sentence": "", "correct_fact": ""}
    return call_json


class J:
    total = done = 0

    def log(self, *a):
        pass

    def step(self):
        pass


def make_set(monkeypatch, bad_first, n=1):
    db.init()
    monkeypatch.setattr(router, "call_json", fake_llm(bad_first))
    pid = db.insert("passages", title="열섬", author="", kind="독서", text=TEXT)
    sid = db.insert("sets", title="세트", school_id=None, grade=2, profile="local", params={"blocks": [{"passage_id": pid, "counts": {"중": n}}]})
    generate.generate_set(J(), sid, None)
    return sid, db.rows("SELECT i.*,s.included FROM items i JOIN set_items s ON s.item_id=i.id WHERE s.set_id=? ORDER BY pos", sid)


def test_pass_first_try(monkeypatch):
    _, its = make_set(monkeypatch, 0)
    assert its[0]["status"] == "ok" and its[0]["included"] == 1


def test_failed_items_are_excluded(monkeypatch):
    _, its = make_set(monkeypatch, 999)
    assert its[0]["status"] == "review" and its[0]["included"] == 0 and its[0]["verify"]["attempts"]


def test_parallel_keeps_order_and_balance(monkeypatch):
    monkeypatch.setitem(router.CFG["profiles"]["local"], "parallel", 5)
    sid, its = make_set(monkeypatch, 0, 10)
    pos = [x["pos"] for x in db.rows("SELECT pos FROM set_items WHERE set_id=? ORDER BY pos", sid)]
    assert len(its) == 10 and pos == list(range(10)) and all(i["status"] == "ok" for i in its)


def test_many_items_answers_even(monkeypatch):
    sid, its = make_set(monkeypatch, 0, 10)
    si = db.rows("SELECT s.perm,i.answer FROM set_items s JOIN items i ON i.id=s.item_id WHERE set_id=? AND included=1", sid)
    c = Counter(x["perm"].index(x["answer"]) for x in si)
    assert len(si) == 10 and set(c.values()) == {2}


# ---------- 화면 API ----------
@pytest.fixture
def client():
    with TestClient(app) as c:
        for login, role in (("boss", "원장"), ("t1", "강사")):
            if not db.one("SELECT 1 x FROM users WHERE login=?", login):
                db.insert("users", login=login, name=login, role=role, pw=auth.hash_pw("pw-" + login))
        yield c


def sign(c, u="boss"):
    assert c.post("/api/login", json={"login": u, "pw": "pw-" + u}).status_code == 200


def test_auth_required(client):
    client.cookies.clear()
    for path in ("/api/me", "/api/bank", "/api/sets", "/api/figures/1", "/api/materials"):
        assert client.get(path).status_code == 401
    assert client.post("/api/login", json={"login": "boss", "pw": "x"}).status_code == 401


def test_cloud_needs_key_and_director(client):
    sign(client)
    assert client.put("/api/settings", json={"profile": "cloud"}).status_code == 400
    sign(client, "t1")
    assert client.put("/api/settings", json={"profile": "local"}).status_code == 403


def test_exclude_renumbers_and_pdf_order(client, monkeypatch):
    sid, its = make_set(monkeypatch, 0, 3)
    sign(client)
    db.update("sets", sid, title="열섬 세트")
    r = client.put(f"/api/sets/{sid}/include", json={"item_id": its[0]["id"], "included": False}).json()
    assert sum(i["included"] for i in r["items"]) == 2
    pdf = client.get(f"/api/sets/{sid}/pdf")
    assert pdf.headers["content-type"] == "application/pdf"
    pages = [p.extract_text() for p in PdfReader(io.BytesIO(pdf.content)).pages]
    assert "2." in pages[0] and "3. 윗글" not in pages[0]
    assert "정답과 해설" not in pages[0] and any("정답과 해설" in p for p in pages[1:])
    assert all("우리국어학원" in p and "2학년" in p for p in pages)


def test_bank_filter_edit_conflict(client, monkeypatch):
    sid, its = make_set(monkeypatch, 0, 2)
    sign(client)
    client.post(f"/api/sets/{sid}/bank")
    got = client.get("/api/bank", params={"grade": 2, "difficulty": "중", "type": its[0]["type"]}).json()
    assert its[0]["id"] in [g["id"] for g in got]
    assert client.get("/api/bank", params={"grade": 3}).json() == []
    v = [i for i in client.get(f"/api/sets/{sid}").json()["items"] if i["id"] == its[0]["id"]][0]
    v["choices"][0] = "고친 선지 문장이 여기에 들어간다."
    assert client.put(f"/api/items/{v['id']}", json=v).status_code == 200
    back = [i for i in client.get(f"/api/sets/{sid}").json()["items"] if i["id"] == v["id"]][0]
    assert back["choices"] == v["choices"] and back["answer"] == v["answer"]
    sign(client, "t1")
    assert client.put(f"/api/items/{v['id']}", json=v).status_code == 409


def test_material_outputs(client):
    sign(client)
    pid = client.post("/api/passages", json={"title": "열섬", "kind": "독서", "text": TEXT}).json()["id"]
    m = {"genre": "설명문", "theme": "열섬의 원인", "overview": "개관", "features": ["정의"], "points": ["p"], "vocab": [{"word": "방출", "meaning": "내보냄"}],
         "questions": [{"q": "까닭은?", "a": "비밀답안"}], "sections": [{"quote": TEXT, "heading": "뜻", "explain": "열이 천천히 방출된다.", "keywords": ["방출"]}]}
    mid = db.insert("materials", passage_id=pid, content=m, profile="local")
    t = {w: "".join(p.extract_text() for p in PdfReader(io.BytesIO(client.get(f"/api/materials/{mid}/{w}.pdf").content)).pages) for w in ("teacher", "student")}
    assert "비밀답안" in t["teacher"] and "비밀답안" not in t["student"]
    from docx import Document
    for w in ("teacher", "student"):
        d = Document(io.BytesIO(client.get(f"/api/materials/{mid}/{w}.docx").content))
        txt = "\n".join(p.text for p in d.paragraphs)
        assert ("비밀답안" in txt) == (w == "teacher")


# ---------- 클라우드 경로: 모의 서버로 요청 형식 확인 ----------
class Mock(BaseHTTPRequestHandler):
    seen = []

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        Mock.seen.append((self.path, dict(self.headers), body))
        if "chat/completions" in self.path:
            out = json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": '{"a":"g"}'}}],
                              "usage": {"prompt_tokens": 100, "completion_tokens": 10}}).encode()
            self.send_response(200)
            self.send_header("content-type", "application/json")
            self.end_headers()
            self.wfile.write(out)
            return
        self.send_response(200)
        self.send_header("content-type", "text/event-stream")
        self.end_headers()
        ev = [("message_start", {"message": {"id": "m", "type": "message", "role": "assistant", "model": body["model"], "content": [], "stop_reason": None,
                                             "stop_sequence": None, "usage": {"input_tokens": 1000, "output_tokens": 1}}}),
              ("content_block_start", {"index": 0, "content_block": {"type": "text", "text": ""}}),
              ("content_block_delta", {"index": 0, "delta": {"type": "text_delta", "text": '{"a":"c"}'}}),
              ("content_block_stop", {"index": 0}),
              ("message_delta", {"delta": {"stop_reason": "end_turn", "stop_sequence": None}, "usage": {"output_tokens": 100}}),
              ("message_stop", {})]
        for name, d in ev:
            self.wfile.write(f"event: {name}\ndata: {json.dumps({'type': name, **d})}\n\n".encode())

    def log_message(self, *a):
        pass


def test_cloud_profile_routes_to_two_vendors(monkeypatch):
    db.init()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Mock)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test")
    monkeypatch.setenv("ANTHROPIC_BASE_URL", url)
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.setenv("GEMINI_BASE_URL", url)
    router._cache.clear()
    schema = generate.obj(a=generate.S, l=generate.arr(generate.S, 4, 4))
    png = b"\x89PNG\r\n\x1a\n"
    assert router.call_json("generate", "s", "u", schema, images=[png], prof="cloud") == {"a": "c"}
    assert router.call_json("verify", "s", "u", schema, images=[png], prof="cloud") == {"a": "g"}
    router._cache.clear()
    (p1, h1, b1), (p2, h2, b2) = Mock.seen[-2:]
    assert p1.startswith("/v1/messages") and b1["model"] == "claude-opus-5-5" and b1["stream"] is True
    assert b1["output_config"]["effort"] == "high" and b1["output_config"]["format"]["type"] == "json_schema"
    assert "minItems" not in json.dumps(b1) and b1["output_config"]["format"]["schema"]["additionalProperties"] is False
    assert b1["fallbacks"] == "default" and not {"temperature", "thinking", "top_p"} & b1.keys()
    assert b1["messages"][0]["content"][0]["source"]["media_type"] == "image/png"
    assert b2["model"] == "gemini-3.8-flash" and b2["response_format"]["json_schema"]["strict"] is True
    assert b2["messages"][1]["content"][1]["image_url"]["url"].startswith("data:image/png;base64,")
    u = db.rows("SELECT * FROM usage ORDER BY id DESC LIMIT 2")
    assert u[1]["krw"] == pytest.approx((1000 * 4 + 100 * 20) / 1e6 * 1400)


def test_cloud_without_key_fails_clearly():
    router._cache.clear()
    with pytest.raises(providers.LLMError, match="ANTHROPIC_API_KEY"):
        router.call("generate", "s", "u", prof="cloud")
