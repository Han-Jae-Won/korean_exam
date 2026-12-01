"""계정 6개와 예시 학교를 만든다. 임의 비밀번호는 data/initial_accounts.txt 에 저장된다(git 제외)."""
import secrets

from . import auth, db

ACCOUNTS = [("director", "원장", "원장")] + [(f"teacher{i}", f"선생님 {i}", "강사") for i in range(1, 6)]


def main():
    db.init()
    if db.one("SELECT 1 x FROM users"):
        print("이미 계정이 있습니다.")
        return
    lines = []
    for login, name, role in ACCOUNTS:
        pw = secrets.token_urlsafe(9)
        db.insert("users", login=login, name=name, role=role, pw=auth.hash_pw(pw))
        lines.append(f"{login}\t{pw}\t{name}")
    for s in ("한빛고", "새솔고"):
        db.insert("schools", name=s)
    (db.DATA / "initial_accounts.txt").write_text("\n".join(lines), "utf-8")
    print("data/initial_accounts.txt 에 초기 계정을 저장했습니다.")


if __name__ == "__main__":
    main()
