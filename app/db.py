import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = Path(os.environ.get("EXAM_DATA", ROOT / "data"))
FIG = DATA / "figures"

SCHEMA = """
CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY, login TEXT UNIQUE, name TEXT, role TEXT, pw TEXT);
CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY, user_id INTEGER, expires REAL);
CREATE TABLE IF NOT EXISTS schools(id INTEGER PRIMARY KEY, name TEXT UNIQUE, style_guide TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS passages(id INTEGER PRIMARY KEY, title TEXT, author TEXT DEFAULT '', kind TEXT, text TEXT,
  created_by INTEGER, created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS figures(id INTEGER PRIMARY KEY, passage_id INTEGER, file TEXT, caption TEXT DEFAULT '');
CREATE TABLE IF NOT EXISTS sets(id INTEGER PRIMARY KEY, title TEXT, school_id INTEGER, grade INTEGER, profile TEXT, params TEXT,
  created_by INTEGER, created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS items(id INTEGER PRIMARY KEY, passage_id INTEGER, school_id INTEGER, grade INTEGER, difficulty TEXT, type TEXT,
  source TEXT, stem TEXT, polarity TEXT, bogi TEXT DEFAULT '', choices TEXT, notes TEXT, answer INTEGER, explanation TEXT,
  evidence TEXT DEFAULT '', figure_id INTEGER, status TEXT, verify TEXT DEFAULT '{}', bank INTEGER DEFAULT 0, version INTEGER DEFAULT 1,
  updated_by INTEGER, created_at TEXT DEFAULT (datetime('now','localtime')), updated_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS set_items(id INTEGER PRIMARY KEY, set_id INTEGER, item_id INTEGER, pos INTEGER, included INTEGER, perm TEXT,
  UNIQUE(set_id,item_id));
CREATE TABLE IF NOT EXISTS materials(id INTEGER PRIMARY KEY, passage_id INTEGER, content TEXT, profile TEXT, created_by INTEGER,
  created_at TEXT DEFAULT (datetime('now','localtime')));
CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY, kind TEXT, status TEXT, done INTEGER DEFAULT 0, total INTEGER DEFAULT 0,
  log TEXT DEFAULT '[]', result TEXT, error TEXT, user_id INTEGER, started REAL, finished REAL);
CREATE TABLE IF NOT EXISTS usage(id INTEGER PRIMARY KEY, ts TEXT DEFAULT (datetime('now','localtime')), job_id INTEGER, role TEXT,
  provider TEXT, model TEXT, in_tok INTEGER, out_tok INTEGER, ms INTEGER, krw REAL);
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT);
CREATE INDEX IF NOT EXISTS ix_items ON items(bank,school_id,grade,difficulty,type);
"""
JSON_COLS = {"choices", "notes", "verify", "params", "content", "log", "perm", "result"}


@contextmanager
def db():
    con = sqlite3.connect(DATA / "exam.db", timeout=20)
    con.row_factory = sqlite3.Row
    try:
        yield con
        con.commit()
    finally:
        con.close()


def init():
    DATA.mkdir(parents=True, exist_ok=True)
    FIG.mkdir(exist_ok=True)
    with db() as c:
        c.execute("PRAGMA journal_mode=WAL")
        c.executescript(SCHEMA)
        c.execute("UPDATE jobs SET status='failed', error='서버가 다시 시작되어 중단됨' WHERE status IN ('queued','running')")


def d(row):
    if row is None:
        return None
    o = dict(row)
    for k in JSON_COLS & o.keys():
        if isinstance(o[k], str):
            try:
                o[k] = json.loads(o[k])
            except ValueError:
                pass
    return o


def rows(sql, *a):
    with db() as c:
        return [d(r) for r in c.execute(sql, a)]


def one(sql, *a):
    with db() as c:
        return d(c.execute(sql, a).fetchone())


def run(sql, *a):
    with db() as c:
        return c.execute(sql, a).lastrowid


def _v(v):
    return json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v


def insert(table, **kw):
    return run(f"INSERT INTO {table}({','.join(kw)}) VALUES({','.join('?' * len(kw))})", *map(_v, kw.values()))


def update(table, id, **kw):
    run(f"UPDATE {table} SET {','.join(k + '=?' for k in kw)} WHERE id=?", *map(_v, kw.values()), id)
