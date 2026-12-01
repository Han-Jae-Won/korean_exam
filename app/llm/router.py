"""역할(ocr/plan/generate/verify/material)별로 설정된 모델을 골라 호출하고 사용량을 기록한다."""
import json
import os
import re
import threading
import time

from .. import db
from .providers import TYPES, LLMError

CFG = json.loads((db.ROOT / "config" / "llm.json").read_text("utf-8"))
_cache, _lock = {}, threading.Lock()
current_job = threading.local()


def profile_name():
    r = db.one("SELECT value FROM settings WHERE key='profile'")
    return r["value"] if r else os.environ.get("LLM_PROFILE", "local")


def profile(name=None):
    return CFG["profiles"][name or profile_name()]


def missing_keys(name):
    p = CFG["profiles"][name]
    need = {CFG["providers"][v["provider"]].get("key_env") for v in p.values() if isinstance(v, dict)}
    return sorted(k for k in need if k and not os.environ.get(k))


def _provider(name):
    with _lock:
        if name not in _cache:
            c = CFG["providers"][name]
            _cache[name] = TYPES[c["type"]](c)
        return _cache[name]


def cost_krw(model, i, o):
    p = CFG["price_usd_per_mtok"].get(model)
    return 0.0 if not p else (i * p[0] + o * p[1]) / 1e6 * CFG["usd_krw"]


def call(role, system, user, schema=None, images=(), prof=None, max_tokens=3000):
    r = profile(prof)[role]
    t = time.time()
    text, i, o = _provider(r["provider"]).call(r, system, user, schema, images, max_tokens)
    db.insert("usage", job_id=getattr(current_job, "id", None), role=role, provider=r["provider"], model=r["model"],
              in_tok=i, out_tok=o, ms=int((time.time() - t) * 1000), krw=cost_krw(r["model"], i, o))
    return text


def call_json(role, system, user, schema, images=(), prof=None, max_tokens=3000):
    err = None
    for _ in range(2):
        text = call(role, system, user, schema, images, prof, max_tokens)
        try:
            return json.loads(re.sub(r"^```(json)?|```$", "", text.strip()).strip())
        except ValueError as e:
            err = e
    raise LLMError(f"모델이 올바른 JSON을 내지 않았습니다: {err}")
