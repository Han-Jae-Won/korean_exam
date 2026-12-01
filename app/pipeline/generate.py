"""출제 계획 -> 문항 작성 -> 코드 검사 -> 다른 AI의 블라인드 풀이·해설 검토 -> 실패 시 재작성"""
import re
from collections import Counter
from concurrent.futures import ThreadPoolExecutor

from .. import db
from ..llm import router
from ..llm.providers import LLMError
from . import rules
from .types import LEVEL, NEG, POS, TYPES, allowed

S = {"type": "string"}


def obj(**p):
    return {"type": "object", "properties": p, "required": list(p)}


def arr(x, lo=None, hi=None):
    o = {"type": "array", "items": x}
    if lo:
        o["minItems"] = lo
    if hi:
        o["maxItems"] = hi
    return o


ROLE = "당신은 대한민국 고등학교 국어 내신 시험을 20년간 출제한 교사입니다. 한국어로만 쓰고, 지문에 없는 사실을 만들지 않습니다."
VERIFIER = "당신은 고등학교 국어 시험의 검토 위원입니다. 정답을 모르는 상태에서 지문만 근거로 엄격하게 판단합니다. 한국어로만 씁니다."


def passage_block(p):
    head = p["title"] + (f" - {p['author']}" if p.get("author") else "")
    return f"[지문: {head}]\n{p['text']}\n[지문 끝]"


# ---------- 1. 출제 계획 ----------
def plan(p, counts, guide, prof, has_fig):
    skip = router.profile(prof).get("exclude_types", [])
    types = [t for t in allowed(p["kind"], has_fig) if t not in skip]
    want = [lv for lv in ("하", "중", "상") for _ in range(counts.get(lv, 0))]
    schema = obj(items=arr(obj(type={"type": "string", "enum": types}, focus=S), len(want), len(want)))
    msg = (f"{passage_block(p)}\n\n이 지문으로 오지선다 문항 {len(want)}개를 낼 계획을 세우시오.\n"
           f"문항별 난이도는 차례대로 {', '.join(want)}이다.\n"
           "- type: 아래 유형 중 하나. 같은 유형에 몰리지 않게 한다.\n"
           + "\n".join(f"  · {t}: {TYPES[t][2]}" for t in types) +
           "\n- focus: 지문에서 물을 핵심 내용(한 문장). 문항마다 서로 다른 부분을 고른다."
           + (f"\n\n[이 학교의 출제 경향]\n{guide}" if guide else ""))
    got = []
    try:
        got = router.call_json("plan", ROLE, msg, schema, prof=prof, max_tokens=2000)["items"]
    except (LLMError, KeyError):
        pass
    cnt, specs = Counter(), []
    ratio = router.profile(prof).get("positive_ratio", 0.5)  # 긍정 발문(네 오답이 모두 거짓이어야 함)의 비율
    cap = -(-len(want) // len(types)) + 1
    for i, lv in enumerate(want):
        g = got[i] if i < len(got) else {}
        t = g.get("type")
        if t not in types or cnt[t] >= cap:
            t = min(types, key=lambda x: cnt[x])
        cnt[t] += 1
        specs.append({"difficulty": lv, "type": t, "focus": g.get("focus", ""), "polarity": POS if int((i + 1) * ratio) > int(i * ratio) else NEG})
    if has_fig and specs and not cnt["자료 해석"]:
        specs[-1].update(type="자료 해석")
    return specs


# ---------- 2. 문항 작성 ----------
DRAFT = obj(bogi=S, evidence=S, answer=obj(text=S, why=S), wrongs=arr(obj(text=S, why=S), 4, 4), explanation=S)


def draft(p, spec, guide, feedback, avoid, prof, image):
    t = spec["type"]
    stem = TYPES[t][1][spec["polarity"]]
    neg = spec["polarity"] == NEG
    if neg:
        how = ("- answer: 정답 선지. 지문과 어긋나는 '틀린 진술'이어야 한다. 지문의 사실 하나를 골라 대상, 방향, 원인, 조건 중 하나를 분명히 반대로 바꾼다.\n"
               "- wrongs: 나머지 네 선지. 모두 지문에 비추어 '맞는 진술'이어야 한다. 서로 다른 문장을 근거로 쓴다.\n")
    else:
        how = ("- answer: 정답 선지. 지문으로 분명히 확인되는 '맞는 진술'이어야 한다. 지문을 그대로 베끼지 말고 바꾸어 쓴다.\n"
               "- wrongs: 나머지 네 선지. 모두 지문과 분명히 어긋나는 '틀린 진술'이어야 한다. 애매하게 맞을 수 있으면 안 된다.\n")
    msg = (f"{passage_block(p)}\n\n"
           f"위 지문으로 오지선다 문항 하나를 만드시오.\n발문: {stem}\n유형: {t} - {TYPES[t][2]}\n"
           f"난이도: {spec['difficulty']} - {LEVEL[spec['difficulty']]}\n" + (f"물을 내용: {spec['focus']}\n" if spec["focus"] else "") +
           "\n작성 규칙\n" + how +
           "- text: 선지 문장. '~다.'로 끝나는 완결된 한 문장, 다섯 선지의 길이를 비슷하게(20~60자) 한다. 번호를 붙이지 않는다.\n"
           "- why: 그 선지가 맞거나 틀린 까닭을 지문 근거로 한 문장.\n"
           "- evidence: 정답을 판단할 수 있는 지문 문장을 한 글자도 바꾸지 말고 그대로 옮긴다.\n"
           "- explanation: 정답의 까닭을 2~3문장으로 설명한다. 선지 번호를 쓰지 않는다.\n"
           + ("- bogi: <보기> 글 2~4문장(50자 이상).\n" if TYPES[t][3] else "- bogi: 빈 문자열.\n")
           + (f"\n[이 학교의 출제 경향]\n{guide}\n" if guide else "")
           + (f"\n이미 낸 정답과 겹치지 않게 한다: {' / '.join(avoid[-4:])}\n" if avoid else "")
           + (f"\n[직전 초안이 반려된 까닭 - 반드시 고칠 것]\n{feedback}\n" if feedback else ""))
    j = router.call_json("generate", ROLE, msg, DRAFT, images=[image] if image else (), prof=prof)
    cs = [j["answer"]] + j["wrongs"]
    return {"stem": stem, "polarity": spec["polarity"], "bogi": j["bogi"].strip() if TYPES[t][3] else "",
            "choices": [cut(c["text"]) for c in cs], "notes": [c["why"].strip() for c in cs], "answer": 0,
            "explanation": neutral(j["explanation"].strip()), "evidence": j["evidence"].strip()}


def cut(s):
    return rules.plain(re.sub(r"^\s*(?:[①-⑤]|\(?[A-E1-5]\)|[1-5]\.)\s*", "", s))


def neutral(s):
    """해설에서 선지 번호를 가리키는 말을 '정답 선지'로 바꾼다(정답 번호를 다시 배정해도 틀어지지 않게)."""
    s = re.sub(r"정답(?:인|은)?\s*(?:[①-⑤]|[1-5]\s*번)\s*(?:선택지|선지)?", "정답 선지", s)
    return re.sub(r"(?:선지|선택지)\s*[1-5]번?|[1-5]\s*번\s*(?:선지|선택지)", "정답 선지", s)


# ---------- 2-1. 틀린 선지만 고치기 ----------
def wanted(it, i):
    """i번 선지가 맞는 진술이어야 하는지 틀린 진술이어야 하는지"""
    return "맞음" if (i == it["answer"]) == (it["polarity"] == POS) else "틀림"


def repair(p, it, bad, prof, image):
    schema = obj(fixed=arr(obj(text=S, why=S), len(bad), len(bad)))
    keep = [c for i, c in enumerate(it["choices"]) if i not in bad]
    ask = "\n".join(f"- 버릴 선지: {it['choices'][i]}\n  까닭: {why}\n  새 선지는 지문에 비추어 "
                    + ("분명히 '맞는' 진술이어야 한다." if wanted(it, i) == "맞음"
                       else "분명히 '틀린' 진술이어야 한다. 지문의 한 문장에서 대상이나 방향을 정반대로 바꾼다.")
                    for i, why in bad.items())
    msg = (f"{passage_block(p)}\n\n" + (f"<보기>\n{it['bogi']}\n\n" if it["bogi"] else "") +
           f"발문: {it['stem']}\n그대로 둘 선지:\n" + "\n".join("- " + c for c in keep) +
           f"\n\n아래 선지 {len(bad)}개를 차례대로 새로 쓰시오.\n{ask}\n\n"
           "text는 '~다.'로 끝나는 20~60자 평서문으로 쓰고 그대로 둘 선지와 내용이 겹치지 않게 한다. why는 맞거나 틀린 까닭 한 문장.")
    out = router.call_json("generate", ROLE, msg, schema, images=[image] if image else (), prof=prof)["fixed"]
    if len(out) != len(bad):
        raise LLMError("선지를 모두 고치지 못했습니다.")
    for i, n in zip(bad, out):
        it["choices"][i], it["notes"][i] = cut(n["text"]), n["why"].strip()


def rewrite_explanation(p, it, problem, prof, image):
    msg = (f"{passage_block(p)}\n\n" + (f"<보기>\n{it['bogi']}\n\n" if it["bogi"] else "") +
           f"발문: {it['stem']}\n정답 선지: {it['choices'][it['answer']]}\n근거: {it['evidence']}\n"
           + (f"고칠 점: {problem}\n" if problem else "") +
           "이 선지가 정답인 까닭을 지문 근거로 2~3문장의 해설로 쓰시오. 선지 번호를 쓰지 않는다.")
    it["explanation"] = neutral(router.call_json("generate", ROLE, msg, obj(explanation=S), images=[image] if image else (), prof=prof)["explanation"].strip())


# ---------- 3. 교차 검증 ----------
JUDGE = obj(judgments=arr(obj(reason=S, verdict={"type": "string", "enum": ["맞음", "틀림", "판단 불가"]}), 5, 5))


def blind_solve(p, it, prof, image):
    """정답을 숨긴 채 풀게 한다. 설정된 횟수만큼 선지 순서를 바꿔 다시 풀고 한 번이라도 어긋나면 반려한다."""
    js = []
    for n in range(router.profile(prof).get("verify_rounds", 1)):
        order = list(range(5)) if n == 0 else rules.random.sample(range(5), 5)
        view = {**it, "choices": [it["choices"][k] for k in order], "answer": order.index(it["answer"])}
        ok, bad, got = solve_once(p, view, prof, image)
        back = [None] * 5
        for shown, k in enumerate(order):
            back[k] = got[shown]
        js = js or back
        if not ok:
            return False, {order[i]: w for i, w in bad.items()}, back
    return True, {}, js


def solve_once(p, it, prof, image):
    """선지마다 참·거짓을 판정하게 하고, 그 결과를 정답표와 비교한다."""
    ch = "\n".join(f"{i + 1}) {c}" for i, c in enumerate(it["choices"]))
    msg = (f"{passage_block(p)}\n\n" + (f"<보기>\n{it['bogi']}\n\n" if it["bogi"] else "") +
           f"다음은 '{it['stem']}'라는 문항의 다섯 선지입니다.\n{ch}\n\n"
           "발문이 긍정인지 부정인지는 신경 쓰지 말고, 선지 1)부터 5)까지 차례로 그 진술 자체가 지문에 비추어 맞는지 틀린지 판정하시오.\n"
           "- reason: 지문의 어느 부분과 일치하거나 어긋나는지 한 문장.\n- verdict: 맞음 / 틀림 / 판단 불가(지문만으로 알 수 없음).")
    js = router.call_json("verify", VERIFIER, msg, JUDGE, images=[image] if image else (), prof=prof)["judgments"]
    if len(js) != 5:
        raise LLMError("검증 모델이 선지 5개를 모두 판정하지 않았습니다.")
    bad = {}
    for i, j in enumerate(js):
        want = wanted(it, i)
        if j["verdict"] != want and not (j["verdict"] == "판단 불가" and want == "틀림"):
            bad[i] = f"'{want}'이어야 하는데 검증 결과는 '{j['verdict']}' - {j['reason']}"
    return not bad, bad, js


REVIEW = obj(wrong_sentence=S, correct_fact=S)


def review_explanation(p, it, prof, image):
    """해설 문장 가운데 지문과 사실이 반대인 것만 찾는다. 해설에 없는 문장을 지적하면 무시한다."""
    msg = (f"{passage_block(p)}\n\n" + (f"<보기>\n{it['bogi']}\n\n" if it["bogi"] else "") +
           f"발문: {it['stem']}\n정답 선지: {it['choices'][it['answer']]}\n해설: {it['explanation']}\n\n"
           "해설 가운데 지문의 사실과 정반대인 문장이 있으면 wrong_sentence에 그 문장을 그대로 옮기고 correct_fact에 지문의 사실을 쓰시오. "
           "표현이 아쉬운 것이나 설명이 부족한 것은 문제가 아니다. 사실이 어긋난 문장이 없으면 두 칸 모두 빈 문자열로 둔다.")
    j = router.call_json("verify", VERIFIER, msg, REVIEW, images=[image] if image else (), prof=prof)
    w = rules.norm(j["wrong_sentence"])
    hit = len(w) > 8 and w in rules.norm(it["explanation"])
    return not hit, f"'{j['wrong_sentence'][:80]}' → {j['correct_fact'][:80]}"


# ---------- 4. 한 문항 완성 ----------
REPAIRS = 2


def make_item(p, spec, guide, target, prof, avoid, image, log):
    feedback, last, attempts = "", None, []

    def reject(n, stage, problem):
        attempts.append({"n": n, "stage": stage, "problem": problem})
        log(f"{n}차 {stage} 반려: {problem.splitlines()[0][:110]}", "bad")
        return problem

    for n in range(1, router.profile(prof)["max_attempts"] + 1):
        try:
            it = draft(p, spec, guide, feedback, avoid, prof, image)
            if len(it["choices"]) != 5:
                feedback = reject(n, "형식 검사", f"선지가 {len(it['choices'])}개입니다.")
                continue
            perm = rules.perm_for(0, target)
            it.update(choices=[it["choices"][k] for k in perm], notes=[it["notes"][k] for k in perm], answer=target)
            last = it
            ok = False
            for r in range(REPAIRS + 1):
                bad = rules.check_choices(it, p["text"])
                stage = "형식 검사"
                if not bad:
                    ok, bad, js = blind_solve(p, it, prof, image)
                    it["judgments"], stage = js, "블라인드 풀이"
                    if ok or not bad:
                        break
                feedback = reject(n, stage, "\n".join(f"선지 '{it['choices'][i]}' {w}" for i, w in bad.items()))
                if len(bad) > 3 or r == REPAIRS:
                    break
                log(f"문제가 된 선지 {len(bad)}개만 다시 쓰는 중")
                repair(p, it, bad, prof, image)
                it.pop("judgments", None)
            if not ok:
                continue
            errs = rules.check(it, p["text"], TYPES[spec["type"]][3], it["bogi"])
            if errs:
                feedback = reject(n, "형식·근거 검사", "\n".join(errs))
                if any("해설" not in e for e in errs):
                    continue
                rewrite_explanation(p, it, feedback, prof, image)
            for k in range(2):
                ok, why = review_explanation(p, it, prof, image)
                ok = ok and not rules.check(it, p["text"], TYPES[spec["type"]][3], it["bogi"])
                if ok:
                    break
                feedback = reject(n, "해설 검토", why)
                if k == 0:
                    rewrite_explanation(p, it, why, prof, image)
            if not ok:
                continue
        except (LLMError, KeyError) as e:
            if any(x in str(e) for x in ("설정되지", "연결하지", "키가 올바르지", "한도")):
                raise
            feedback = reject(n, "작성", str(e))
            continue
        it.update(status="ok", verify={"attempts": attempts, "tries": n, "judgments": it.pop("judgments")})
        log(f"검증 통과 ({n}차)", "good")
        return it
    if last:
        last.update(status="review", verify={"attempts": attempts, "tries": len(attempts), "judgments": last.pop("judgments", [])})
        log("검증을 통과하지 못해 '확인 필요'로 분류, 인쇄에서 제외", "warn")
    return last


# ---------- 5. 세트 전체 ----------
def generate_set(job, set_id, user_id):
    st = db.one("SELECT * FROM sets WHERE id=?", set_id)
    sch = db.one("SELECT * FROM schools WHERE id=?", st["school_id"])
    prof, guide = st["profile"], (sch or {}).get("style_guide", "")
    blocks = st["params"]["blocks"]
    job.total = sum(sum(b["counts"].values()) for b in blocks)
    todo = []
    for b in blocks:
        p = db.one("SELECT * FROM passages WHERE id=?", b["passage_id"])
        fig = db.one("SELECT * FROM figures WHERE passage_id=? ORDER BY id LIMIT 1", p["id"])
        job.log(f"「{p['title']}」 출제 계획을 세우는 중")
        specs = plan(p, b["counts"], guide, prof, bool(fig))
        for s in specs:
            job.log(f"계획: {s['difficulty']} · {s['type']} · {s['polarity']} - {s['focus'][:60]}", "plan")
        todo += [(p, fig, s) for s in specs]
    targets, avoid = rules.balanced(len(todo)), {}
    jid = getattr(router.current_job, "id", None)

    def one(k):
        router.current_job.id = jid
        p, fig, spec = todo[k]
        tag = f"{k + 1}번" if workers > 1 else ""
        job.log(f"{k + 1}/{len(todo)}번 문항 작성 중: {spec['difficulty']} · {spec['type']}", "head")
        image = (db.FIG / fig["file"]).read_bytes() if fig and spec["type"] == "자료 해석" else None
        it = make_item(p, spec, guide, targets[k], prof, avoid.setdefault(p["id"], []), image,
                       lambda t, kind="info": job.log(f"{tag} {t}".strip(), kind))
        ok = False
        if it:
            avoid[p["id"]].append(it["choices"][it["answer"]])
            it.pop("judgments", None)
            iid = db.insert("items", passage_id=p["id"], school_id=st["school_id"], grade=st["grade"], difficulty=spec["difficulty"],
                            type=spec["type"], source="AI", figure_id=fig["id"] if image else None, updated_by=user_id, **it)
            ok = it["status"] == "ok"
            db.insert("set_items", set_id=set_id, item_id=iid, pos=k, included=int(ok), perm=[0, 1, 2, 3, 4])
        job.step()
        return ok

    # 로컬은 GPU가 하나라 차례로, 클라우드는 여러 문항을 동시에 만든다.
    workers = router.profile(prof).get("parallel", 1)
    with ThreadPoolExecutor(workers) as ex:
        ok = sum(ex.map(one, range(len(todo))))
    pos = len(todo)
    mix(st, pos, job)
    rebalance(set_id)
    job.log(f"완료: {len(todo)}문항 중 {ok}문항 검증 통과", "good")
    return {"set_id": set_id}


def mix(st, pos, job):
    n = int(st["params"].get("mix", 0))
    if not n:
        return
    got = db.rows("""SELECT id FROM items WHERE bank=1 AND status='ok' AND grade=? AND (school_id=? OR school_id IS NULL)
                     AND id NOT IN (SELECT item_id FROM set_items WHERE set_id=?) ORDER BY RANDOM() LIMIT ?""",
                  st["grade"], st["school_id"], st["id"], n)
    for g in got:
        db.insert("set_items", set_id=st["id"], item_id=g["id"], pos=pos, included=1, perm=[0, 1, 2, 3, 4])
        pos += 1
    job.log(f"문제 은행에서 {len(got)}문항을 섞음", "info")


def rebalance(set_id):
    """포함된 문항 기준으로 정답 번호를 다시 고르게 배정한다. 기출은 원래 순서를 지킨다."""
    its = db.rows("""SELECT si.id sid, i.answer, i.source FROM set_items si JOIN items i ON i.id=si.item_id
                     WHERE si.set_id=? AND si.included=1 ORDER BY si.pos""", set_id)
    fixed = Counter(x["answer"] for x in its if x["source"] == "기출")
    free = [x for x in its if x["source"] != "기출"]
    pool = []
    for _ in free:
        c = fixed + Counter(pool)
        low = min(c.get(i, 0) for i in range(5))
        pool.append(rules.random.choice([i for i in range(5) if c.get(i, 0) == low]))
    rules.random.shuffle(pool)
    for x, t in zip(free, pool):
        db.update("set_items", x["sid"], perm=rules.perm_for(x["answer"], t))
