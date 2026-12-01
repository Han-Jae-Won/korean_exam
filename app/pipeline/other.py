"""글자 인식, 수업 자료, 기출 구조화, 출제 경향 추출"""
import re
from difflib import SequenceMatcher

from ..llm import router
from .rules import norm
from .generate import ROLE, S, arr, obj, passage_block

OCR_SYS = "당신은 시험지 글자 인식기입니다. 이미지에 인쇄된 글자만 정확히 옮기고 추측으로 고치거나 덧붙이지 않습니다."


def ocr(image, prof=None):
    t = router.call("ocr", OCR_SYS,
                    "이미지의 글을 위에서 아래로 그대로 옮기시오. 문단 사이는 빈 줄 하나로 나누고, 산문은 같은 문단 안에서 줄을 바꾸지 않는다. "
                    "시는 행과 연을 그대로 지킨다. ㉠, ⓐ 같은 기호도 옮긴다. 그림·도표·그래프 안의 글자와 숫자는 옮기지 않는다. 설명이나 표시 없이 본문만 출력한다.",
                    images=[image], prof=prof, max_tokens=3500)
    return tidy(t)


def ocr_twice(image, bigger, prof=None):
    """크기를 달리해 두 번 읽고, 결과가 갈린 낱말을 선생님이 확인하도록 돌려준다."""
    a, b = ocr(image, prof), ocr(bigger, prof)
    x, y = a.split(), b.split()
    doubts = [[" ".join(x[i1:i2]), " ".join(y[j1:j2])] for op, i1, i2, j1, j2 in SequenceMatcher(None, x, y, autojunk=False).get_opcodes()
              if op != "equal" and norm("".join(x[i1:i2])) != norm("".join(y[j1:j2]))]
    return a, doubts


def tidy(t):
    t = re.sub(r"^```\w*\n?|```$", "", t.strip())
    t = t.replace("\r", "").replace(" ", " ")
    t = re.sub(r"[ \t]+", " ", t)
    return re.sub(r"\n{3,}", "\n\n", t).strip()


def sections(p):
    """연·문단 단위로 나눈다. 인용은 원문에서 자르므로 모델이 바꿀 수 없다."""
    parts = [x.strip() for x in re.split(r"\n\s*\n", p["text"]) if x.strip()]
    if len(parts) > 12:
        n = -(-len(parts) // 12)
        parts = ["\n\n".join(parts[i:i + n]) for i in range(0, len(parts), n)]
    return parts


def material(job, p, prof):
    parts = sections(p)
    job.total = len(parts) + 2
    job.log("작품·지문의 전체 성격을 분석하는 중")
    lit = p["kind"] == "문학"
    o = router.call_json("material", ROLE, passage_block(p) + "\n\n수업 자료의 개관을 만드시오. 지문에서 확인되는 내용만 쓴다.\n"
                         "- genre: 갈래\n- theme: " + ("주제" if lit else "중심 내용") + " 한 문장\n- overview: 전체 해설 3~4문장\n"
                         "- features: " + ("표현상 특징" if lit else "글의 전개 방식과 핵심 개념") + " 3~4개, 각 한 문장",
                         obj(genre=S, theme=S, overview=S, features=arr(S, 3, 4)), prof=prof, max_tokens=1500)
    job.step()
    secs = []
    for i, q in enumerate(parts):
        job.log(f"{i + 1}/{len(parts)} 단락을 해설하는 중")
        s = router.call_json("material", ROLE, passage_block(p) + f"\n\n다음 부분만 해설하시오.\n---\n{q}\n---\n"
                             "- heading: 이 부분의 중심 내용(15자 이내)\n- explain: 선생님이 수업에서 말할 설명 2~3문장\n"
                             "- keywords: explain 문장 안에 실제로 나오는 핵심 낱말 1~3개(학생용 빈칸이 된다)",
                             obj(heading=S, explain=S, keywords=arr(S, 1, 3)), prof=prof, max_tokens=900)
        s["keywords"] = [k for k in s["keywords"] if k and 1 < len(k) <= 12 and k in s["explain"]]
        secs.append({"quote": q, **s})
        job.step()
    job.log("어휘와 확인 문제를 만드는 중")
    e = router.call_json("material", ROLE, passage_block(p) + "\n\n- vocab: 고등학생이 어려워할 낱말 3~5개와 뜻. word는 지문에 나온 형태 그대로\n"
                         "- points: 시험에 나올 만한 핵심 3개, 각 한 문장\n- questions: 서술형 확인 문제 3개(q)와 모범 답안(a)",
                         obj(vocab=arr(obj(word=S, meaning=S), 3, 5), points=arr(S, 3, 3), questions=arr(obj(q=S, a=S), 3, 3)),
                         prof=prof, max_tokens=1800)
    e["vocab"] = [v for v in e["vocab"] if v["word"] and v["word"] in p["text"]]
    job.step()
    job.log("완료", "good")
    return {**o, "sections": secs, **e}


def parse_past(text, prof=None):
    return router.call_json("plan", ROLE, "다음은 학교 기출 문제의 글자다. 문항별로 나누어 구조화하시오. 글을 고치거나 지어내지 않는다.\n"
                            "- stem: 발문(번호 제외)\n- bogi: <보기>가 있으면 그 글, 없으면 빈 문자열\n- choices: 선지 5개(번호 제외)\n"
                            "- answer: 글에 정답이 적혀 있으면 1~5, 없으면 0\n- explanation: 해설이 적혀 있으면 옮기고 없으면 빈 문자열\n\n" + text,
                            obj(items=arr(obj(stem=S, bogi=S, choices=arr(S, 5, 5), answer={"type": "integer"}, explanation=S))),
                            prof=prof, max_tokens=4000)["items"]


def trend(text, prof=None):
    j = router.call_json("plan", ROLE, "다음은 한 학교의 최근 기출 시험지 글이다. 앞으로 변형 문제를 낼 때 따를 출제 규칙을 정리하시오. "
                         "시험지에서 확인되는 것만 쓰고 추측하지 않는다.\n- stems: 자주 쓰는 발문 표현\n- types: 자주 나오는 유형과 대략의 비중\n"
                         "- distractors: 오답 선지를 만드는 방식\n- style: 선지의 길이, 문체, <보기> 활용 등 형식 특징\n\n" + text,
                         obj(stems=arr(S, 1, 5), types=arr(S, 1, 5), distractors=arr(S, 1, 4), style=arr(S, 1, 4)), prof=prof, max_tokens=2000)
    name = {"stems": "발문", "types": "유형", "distractors": "오답 구성", "style": "형식"}
    return "\n".join(f"[{name[k]}]\n" + "\n".join("- " + x for x in j[k]) for k in name)
