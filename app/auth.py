import hashlib
import hmac
import secrets
import time

from fastapi import HTTPException, Request

from . import db

TTL = 60 * 60 * 24 * 14
_fails = {}


def hash_pw(pw, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 300_000).hex()


def check_pw(pw, stored):
    return hmac.compare_digest(hash_pw(pw, stored.split("$")[0]), stored)


def _h(tok):
    return hashlib.sha256(tok.encode()).hexdigest()


def login(login, pw):
    n, t = _fails.get(login, (0, 0))
    if n >= 5 and time.time() - t < 60:
        raise HTTPException(429, "로그인 시도가 많습니다. 1분 뒤 다시 시도하세요.")
    u = db.one("SELECT * FROM users WHERE login=?", login)
    if not u or not check_pw(pw, u["pw"]):
        _fails[login] = (n + 1 if time.time() - t < 60 else 1, time.time())
        raise HTTPException(401, "아이디나 비밀번호가 맞지 않습니다.")
    _fails.pop(login, None)
    tok = secrets.token_urlsafe(32)
    db.run("INSERT INTO sessions VALUES(?,?,?)", _h(tok), u["id"], time.time() + TTL)
    return tok


def user(request: Request):
    u = db.one("SELECT u.id,u.login,u.name,u.role FROM sessions s JOIN users u ON u.id=s.user_id WHERE s.token=? AND s.expires>?",
               _h(request.cookies.get("sid", "")), time.time())
    if not u:
        raise HTTPException(401, "로그인이 필요합니다.")
    return u


def logout(tok):
    db.run("DELETE FROM sessions WHERE token=?", _h(tok))
