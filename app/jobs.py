import json
import queue
import threading
import time
import traceback

from . import db
from .llm import router

_q = queue.Queue()
_fns = {}


class Job:
    def __init__(self, id):
        self.id, self.lines, self.done, self.total = id, [], 0, 0

    def log(self, text, kind="info"):
        self.lines.append({"t": time.strftime("%H:%M:%S"), "kind": kind, "text": text})
        self.save()

    def step(self, n=1):
        self.done += n
        self.save()

    def save(self):
        db.run("UPDATE jobs SET done=?,total=?,log=? WHERE id=?", self.done, self.total,
               json.dumps(self.lines, ensure_ascii=False), self.id)


def submit(kind, user_id, fn):
    id = db.insert("jobs", kind=kind, status="queued", user_id=user_id)
    _fns[id] = fn
    _q.put(id)
    return id


def _work():
    while True:
        id = _q.get()
        fn, job = _fns.pop(id), Job(id)
        router.current_job.id = id
        db.run("UPDATE jobs SET status='running',started=? WHERE id=?", time.time(), id)
        try:
            res = fn(job)
            db.run("UPDATE jobs SET status='done',result=?,finished=? WHERE id=?",
                   json.dumps(res, ensure_ascii=False), time.time(), id)
        except Exception as e:
            traceback.print_exc()
            db.run("UPDATE jobs SET status='failed',error=?,finished=? WHERE id=?", str(e), time.time(), id)


def start():
    threading.Thread(target=_work, daemon=True).start()
