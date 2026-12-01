"""모델 없이 코드로 확인하는 형식·근거 검사와 정답 번호 배정."""
import random
import re

NUM = re.compile(r"[①-⑤]|(?:선지|선택지|정답)\s*[1-5]|[1-5]\s*번\s*(?:선지|선택지)|(?:보기)\s*[1-5]")
FOREIGN = re.compile(r"[㐀-䶿一-鿿぀-ヿЀ-ӿ]")


def norm(s):
    return re.sub(r"[^0-9A-Za-z가-힣]", "", s or "")


def hanja_outside(text, passage):
    return sorted(set(FOREIGN.findall(text)) - set(passage))


def quoted_in(quote, passage):
    """근거 인용이 지문에 실제로 있는지: 완전 일치 또는 6글자 조각의 75% 이상 일치"""
    q, p = norm(quote), norm(passage)
    if len(q) < 4:
        return False
    if q in p:
        return True
    if len(q) < 12:
        return False
    grams = [q[i:i + 6] for i in range(len(q) - 5)]
    return sum(g in p for g in grams) / len(grams) >= 0.75


ADJ = ("필요", "중요", "유리", "불리", "적합", "가능", "동일", "명확", "분명", "다양", "강", "약", "충분", "부족", "비슷", "뚜렷")


def plain(s):
    """선지 어미를 시험지 문체(~다)로 바꾼다. 확실한 꼴만 바꾸고 나머지는 검사에서 반려한다."""
    m = re.match(r"^(.*?)(.)니다(\.?)$", s.strip(), re.S)
    if not m:
        return s.strip()
    head, c, dot = m.groups()
    if c == "습":
        jong = (ord(head[-1]) - 0xAC00) % 28 if head and "가" <= head[-1] <= "힣" else 0
        return head + "다" + dot if jong in (18, 20) else s.strip()  # ㅄ, ㅆ
    if c == "입":
        return head + "이다" + dot
    if c == "합":
        return head + ("하다" if head.endswith(ADJ) else "한다") + dot
    return head + {"됩": "된다", "집": "진다", "킵": "킨다", "냅": "낸다"}[c] + dot if c in "됩집킵냅" else s.strip()


def check_choices(it, passage):
    """선지별 형식 검사. {선지 번호: 문제}"""
    bad, seen = {}, {}
    ch, src = it["choices"], norm(passage + it.get("bogi", ""))
    mid = sorted(len(c) for c in ch)[2]
    for i, c in enumerate(ch):
        f = hanja_outside(c, passage)
        miss = [q for q in re.findall(r"[‘'“\"]([^’'”\"]{4,})[’'”\"]", c) if norm(q) not in src]
        if len(c.strip()) < 6:
            bad[i] = "너무 짧습니다."
        elif len(c) > 2.6 * max(mid, 12):
            bad[i] = "다른 선지보다 지나치게 깁니다."
        elif norm(c) in seen:
            bad[i] = "다른 선지와 같습니다."
        elif f:
            bad[i] = "지문에 없는 외국 문자가 섞였습니다: " + "".join(f[:5])
        elif miss:
            bad[i] = f"인용한 '{miss[0][:20]}'이(가) 지문에 없습니다."
        elif c.rstrip(". ").endswith("니다"):
            bad[i] = "'~다' 평서형이 아닙니다."
        seen[norm(c)] = i
    return bad


def check(it, passage, needs_bogi=False, bogi_text=""):
    """문항 전체 검사. 해설에 관한 문제는 '해설'로 시작한다."""
    errs = []
    if len(it["choices"]) != 5:
        return [f"선지가 {len(it['choices'])}개입니다."]
    errs += [f"선지 '{it['choices'][i]}' {w}" for i, w in check_choices(it, passage).items()]
    if needs_bogi and len(it.get("bogi", "")) < 30:
        errs.append("<보기>가 비었거나 너무 짧습니다.")
    if not quoted_in(it["evidence"], passage + bogi_text):
        errs.append("근거로 인용한 문장이 지문에 없습니다.")
    if hanja_outside(it["stem"] + it.get("bogi", ""), passage):
        errs.append("<보기>에 외국 문자가 섞였습니다.")
    if NUM.search(it["explanation"]) or len(it["explanation"]) < 15:
        errs.append("해설이 선지 번호를 직접 가리키거나 너무 짧습니다.")
    if hanja_outside(it["explanation"], passage):
        errs.append("해설에 외국 문자가 섞였습니다.")
    return errs


def balanced(n, rng=random):
    """정답 번호를 고르게: 1~5의 개수 차이는 최대 1, 같은 번호가 3번 연속되지 않게"""
    base = [i % 5 for i in range(n)]
    extra = rng.sample(range(5), 5)
    base = [extra[i] for i in base]
    for _ in range(200):
        rng.shuffle(base)
        if all(not (base[i] == base[i + 1] == base[i + 2]) for i in range(n - 2)):
            break
    return base


def perm_for(answer, target, rng=random):
    """정답(answer)이 target 자리에 오도록 선지 순서를 정한다. perm[자리]=원래 선지 번호"""
    rest = [i for i in range(5) if i != answer]
    rng.shuffle(rest)
    rest.insert(target, answer)
    return rest
