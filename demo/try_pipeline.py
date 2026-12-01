"""로컬 모델 품질·속도 측정: 글자 인식, 변형 문제, 수업 자료를 실제로 돌려 본다."""
import difflib
import io
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["EXAM_DATA"] = str(ROOT / "demo" / "out" / "trydata")
sys.path.insert(0, str(ROOT))
from app import db  # noqa: E402
from app.pipeline import generate, other, rules  # noqa: E402
from demo import samples  # noqa: E402


class J:
    done = total = 0

    def log(self, t, kind="info"):
        print(f"  [{kind}] {t}", flush=True)

    def step(self, n=1):
        pass


db.init()
what = sys.argv[1:] or ["ocr", "heat", "azalea", "material"]
if "ocr" in what:
    im, _ = samples.scan()
    b = io.BytesIO()
    im.save(b, "PNG")
    t = time.time()
    got = other.ocr(b.getvalue(), "local")
    print("OCR", round(time.time() - t, 1), "초, 일치율",
          round(difflib.SequenceMatcher(None, rules.norm(samples.HEAT), rules.norm(got), autojunk=False).ratio(), 4))
    for l in difflib.unified_diff(samples.HEAT.split(), got.split(), lineterm="", n=0):
        print("   ", l)
for key, title, author, kind, text in (("heat", "도시 열섬", "", "독서", samples.HEAT), ("azalea", "진달래꽃", "김소월", "문학", samples.AZALEA)):
    p = {"id": 1, "title": title, "author": author, "kind": kind, "text": text}
    if key in what:
        pid = db.insert("passages", title=title, author=author, kind=kind, text=text)
        sid = db.insert("sets", title="t", school_id=None, grade=2, profile="local",
                        params={"blocks": [{"passage_id": pid, "counts": {"하": 2, "중": 2, "상": 2}}]})
        t = time.time()
        generate.generate_set(J(), sid, None)
        print(title, "소요", round(time.time() - t), "초")
        for it in db.rows("SELECT i.* FROM items i JOIN set_items s ON s.item_id=i.id WHERE s.set_id=?", sid):
            print(json.dumps({k: it[k] for k in ("status", "type", "stem", "bogi", "choices", "answer", "explanation", "evidence")}, ensure_ascii=False, indent=1))
    if key == "azalea" and "material" in what:
        t = time.time()
        print(json.dumps(other.material(J(), p, "local"), ensure_ascii=False, indent=1))
        print("수업 자료", round(time.time() - t), "초")
