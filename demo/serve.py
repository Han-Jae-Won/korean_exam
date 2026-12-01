"""시연용 서버. 운영 자료와 섞이지 않게 demo/out/demodata 를 쓰고, 이 PC에서만 열리는 시험 계정을 만든다."""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
os.environ["EXAM_DATA"] = str(ROOT / "demo" / "out" / "demodata")
os.environ["LLM_PROFILE"] = "local"
sys.path.insert(0, str(ROOT))
import uvicorn  # noqa: E402

from app import auth, db  # noqa: E402

db.init()
if not db.one("SELECT 1 x FROM users"):
    db.insert("users", login="demo", name="원장", role="원장", pw=auth.hash_pw("demo-local-only"))
    for s in ("한빛고", "새솔고"):
        db.insert("schools", name=s)
uvicorn.run("app.main:app", host="127.0.0.1", port=8091, log_level="warning")
