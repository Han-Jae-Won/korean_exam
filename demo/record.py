"""로컬 모델로 실제 동작하는 화면을 녹화한다. 기다리는 구간은 배속으로 줄이고 화면에 배속을 표시한다.
CDP 화면 프레임을 시각과 함께 모아 ffmpeg로 합친다(1600x900, H.264)."""
import base64
import io
import json
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pypdfium2
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from demo import samples  # noqa: E402

BASE, OUT = "http://localhost:8091", ROOT / "demo" / "out"
FR = OUT / "frames"
W, H = 1600, 900
shutil.rmtree(FR, ignore_errors=True)
FR.mkdir(parents=True)
frames, marks = [], []  # (시각, 파일), (시각, 배속)
report = {}


def png(im):
    b = io.BytesIO()
    im.save(b, "PNG")
    return b.getvalue()


INIT = """
window.__cap = (t, s) => { let e = document.getElementById('__cap'); if (!e) { e = document.createElement('div'); e.id = '__cap';
  e.style.cssText = 'position:fixed;left:0;right:0;bottom:0;z-index:99;background:#0d241df2;color:#fff;font:600 23px "Noto Sans KR";padding:15px 34px;display:flex;justify-content:space-between;word-break:keep-all;pointer-events:none';
  document.documentElement.appendChild(e); } e.innerHTML = ''; const a = document.createElement('span'); a.textContent = t; e.append(a);
  if (s) { const b = document.createElement('span'); b.textContent = s; b.style.cssText = 'color:#f4cf6b;white-space:nowrap;padding-left:24px'; e.append(b); } e.style.display = t ? 'flex' : 'none'; };
addEventListener('mousemove', ev => { let c = document.getElementById('__cur'); if (!c) { c = document.createElement('div'); c.id = '__cur';
  c.style.cssText = 'position:fixed;z-index:100;width:22px;height:22px;border-radius:50%;background:#e2574c99;border:2px solid #fff;margin:-11px;pointer-events:none'; document.documentElement.appendChild(c); }
  c.style.left = ev.clientX + 'px'; c.style.top = ev.clientY + 'px'; }, true);
"""

with sync_playwright() as pw:
    br = pw.chromium.launch(channel="chrome", args=["--force-color-profile=srgb", "--disable-lcd-text"])
    ctx = br.new_context(viewport={"width": W, "height": H}, locale="ko-KR")
    ctx.grant_permissions(["clipboard-read", "clipboard-write"], origin=BASE)
    ctx.add_init_script(INIT)
    ctx.request.post(BASE + "/api/login", data={"login": "demo", "pw": "demo-local-only"})
    ctx.request.put(BASE + "/api/settings", data={"profile": "local", "academy": "한결국어학원(예시)"})
    pg = ctx.new_page()
    errs = []
    pg.on("pageerror", lambda e: errs.append(str(e)))
    pg.goto(BASE)
    pg.get_by_role("heading", name="변형 문제 만들기").wait_for()
    cdp = ctx.new_cdp_session(pg)

    def on_frame(e):
        f = FR / f"{len(frames):06d}.jpg"
        f.write_bytes(base64.b64decode(e["data"]))
        frames.append((e["metadata"]["timestamp"], f.name))
        cdp.send("Page.screencastFrameAck", {"sessionId": e["sessionId"]})

    cdp.on("Page.screencastFrame", on_frame)
    cdp.send("Page.startScreencast", {"format": "jpeg", "quality": 92, "maxWidth": W, "maxHeight": H, "everyNthFrame": 2})

    def cap(t, s=""):
        pg.evaluate("([t,s]) => __cap(t,s)", [t, s])

    def speed(x):
        marks.append((time.time(), x))

    def pause(s):
        pg.wait_for_timeout(s * 1000)

    def move(loc):
        loc.scroll_into_view_if_needed()
        b = loc.bounding_box()
        pg.mouse.move(b["x"] + b["width"] / 2, b["y"] + min(b["height"] / 2, 60), steps=18)
        pause(.25)

    def click(loc):
        move(loc)
        loc.click()

    def wheel(total, steps=24):
        for _ in range(steps):
            pg.mouse.wheel(0, total / steps)
            pause(.045)

    def show_pdf(resp, title, limit=3):
        doc = pypdfium2.PdfDocument(resp.body())
        n = len(doc)
        for i in range(min(n, limit)):
            im = doc[i].render(scale=1.65).to_pil().convert("RGB")
            b = io.BytesIO()
            im.save(b, "JPEG", quality=92)
            src = "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()
            pg.evaluate("""([src]) => { let e = document.getElementById('__pdf'); if (!e) { e = document.createElement('div'); e.id='__pdf';
              e.style.cssText='position:fixed;inset:0;z-index:90;background:#26332e;overflow:hidden;display:grid;justify-items:center'; document.documentElement.appendChild(e); }
              e.innerHTML = ''; const im = new Image(); im.src = src; im.style.cssText='width:980px;margin-top:20px;transition:transform 2.6s ease-in-out'; e.append(im); }""", [src])
            cap(title.format(p=i + 1, n=n))
            pause(1.5)
            pg.evaluate("() => { const i = document.querySelector('#__pdf img'); i.style.transform = `translateY(-${Math.max(0, i.offsetHeight - innerHeight + 110)}px)`; }")
            pause(3.4)
        pg.evaluate("() => document.getElementById('__pdf').remove()")

    def to_clip(data):
        pg.evaluate("""async b => { const r = await fetch('data:image/png;base64,' + b); await navigator.clipboard.write([new ClipboardItem({'image/png': await r.blob()})]); }""",
                    base64.b64encode(data).decode())

    # 1. 지문 입력
    speed(1)
    cap("시험지 캡처를 Ctrl+V로 붙여 넣습니다")
    pause(1.6)
    im, (fx, fy, fw, fh) = samples.scan()
    to_clip(png(im))
    pg.keyboard.press("Control+V")
    pg.locator(".shot img").wait_for()
    pause(1)
    cap("학원 PC의 로컬 AI가 글자를 읽습니다", "4배속")
    speed(4)
    t = time.time()
    pg.locator(".card textarea").wait_for(timeout=180000)
    report["ocr_sec"] = round(time.time() - t, 1)
    speed(1)
    cap("두 번 읽어 결과가 갈린 낱말을 알려 줍니다")
    pause(1.5)
    d = pg.locator(".doubt")
    report["doubts"] = d.inner_text() if d.count() else ""
    if d.count():
        move(d)
        pause(2.2)
    card = pg.locator(".card").first
    card.locator("input").nth(0).fill("도시 열섬")
    cap("선생님이 원본과 대조해 틀린 글자를 고칩니다")
    pause(1)
    card.locator("textarea").fill(samples.HEAT)
    pause(1.4)
    cap("도표는 마우스로 끌어 선택하면 그림 그대로 문제에 들어갑니다")
    shot = pg.locator(".shot")
    shot.evaluate("e => e.scrollTo({top: 1e5, behavior: 'smooth'})")
    pause(1)
    shot.scroll_into_view_if_needed()
    b = pg.locator(".shot .in").bounding_box()
    k = b["width"] / im.width
    x0, y0 = b["x"] + (fx - 8) * k, b["y"] + (fy - 6) * k
    pg.mouse.move(x0, y0, steps=12)
    pg.mouse.down()
    pg.mouse.move(b["x"] + (fx + fw + 8) * k, min(b["y"] + (fy + fh + 4) * k, b["y"] + b["height"] - 2), steps=30)
    pg.mouse.up()
    pg.locator(".figs img").first.wait_for()
    pause(1.6)

    # 2. 여러 지문
    cap("지문은 한 번에 여러 개 넣을 수 있습니다")
    pg.evaluate("t => navigator.clipboard.writeText(t)", samples.AZALEA)
    pg.evaluate("() => { document.activeElement.blur(); scrollTo(0,0); }")
    pg.keyboard.press("Control+V")
    c2 = pg.locator(".card").nth(1)
    c2.wait_for()
    c2.scroll_into_view_if_needed()
    pause(.6)
    c2.locator("input").nth(0).fill("진달래꽃")
    c2.locator("input").nth(1).fill("김소월")
    c2.locator("select").select_option("문학")
    pause(1.2)
    pg.evaluate("() => scrollTo({top: 0, behavior: 'smooth'})")
    pause(.8)
    cap("학교, 학년, 지문별 난이도 하·중·상 문항 수를 정합니다")
    move(pg.locator("#sc"))
    pg.locator("#sc").select_option(label="한빛고")
    pause(.6)
    for label, v in (("1번 지문 하", 2), ("1번 지문 중", 2), ("1번 지문 상", 1), ("2번 지문 하", 1), ("2번 지문 중", 0), ("2번 지문 상", 0)):
        f = pg.get_by_label(label)
        move(f)
        f.fill(str(v))
        pause(.2)
    pause(.8)
    click(pg.get_by_role("button", name="문항 만들기"))

    # 3. 생성·검증
    pg.locator("#progress").wait_for()
    cap("AI가 출제 계획을 세우고 한 문항씩 만듭니다", "8배속")
    speed(8)
    t = time.time()
    n = 0
    texts = ["AI가 출제 계획을 세우고 한 문항씩 만듭니다", "정답을 숨긴 채 다시 풀어 정답과 선지 오류를 찾습니다", "오류가 나온 선지만 다시 쓰고 또 검증합니다"]
    while "#set/" not in pg.url:
        pause(8)
        n += 1
        if "#set/" not in pg.url:
            cap(texts[min(n // 4, 10 ** 6) % 3], f"8배속 · 실제 {int(time.time() - t) // 60}분 {int(time.time() - t) % 60:02d}초 경과")
        if time.time() - t > 1800:
            raise SystemExit("생성이 30분을 넘음")
    report["gen_sec"] = round(time.time() - t)
    speed(1)
    pg.locator(".q").first.wait_for()
    cap("검증을 통과한 문항만 인쇄 대상이 되고, 정답 번호는 고르게 배정됩니다")
    pause(3)
    pg.mouse.move(800, 600)
    wheel(900, 40)
    pause(.8)
    sid = pg.url.split("/")[-1]
    view = ctx.request.get(f"{BASE}/api/sets/{sid}").json()
    report["items"] = [{k: i[k] for k in ("status", "difficulty", "type", "stem", "bogi", "choices", "answer", "explanation", "included", "figure_id")} |
                       {"tries": len(i["verify"].get("attempts", []))} for i in view["items"]]
    if any(i["status"] != "ok" for i in view["items"]):
        cap("검증을 통과하지 못한 문항은 '확인 필요'로 남기고 인쇄에서 뺍니다")
        move(pg.locator(".tag.review").first)
        pause(2.4)
    pg.evaluate("() => scrollTo({top: 0, behavior: 'smooth'})")
    pause(.9)
    cap("문항마다 해설, 근거, 반려 기록을 볼 수 있습니다")
    s = pg.locator(".q summary").first
    click(s)
    pause(2.6)
    s.click()
    cap("원하지 않는 문항을 빼면 번호가 다시 매겨집니다")
    box = pg.locator(".q:not(.off) input[type=checkbox]").nth(1)
    click(box)
    pause(2.2)
    if report["items"] and sum(i["included"] for i in report["items"]) <= 3:
        pg.locator(".q input[type=checkbox]").nth(1).click()
        cap("다시 넣을 수도 있습니다")
        pause(1.2)
    pg.evaluate("() => scrollTo({top: 0, behavior: 'smooth'})")
    pause(.6)
    cap("PDF를 만듭니다")
    move(pg.get_by_role("button", name="PDF 만들기"))
    pause(.5)
    pdf = ctx.request.get(f"{BASE}/api/sets/{sid}/pdf", timeout=120000)
    (OUT / "sample_exam.pdf").write_bytes(pdf.body())
    show_pdf(pdf, "지문과 문제를 먼저, 정답과 해설은 다음 장에 싣습니다 ({p}/{n}쪽)", 4)

    # 4. 문제 은행
    cap("고른 문항을 문제 은행에 쌓아 둡니다")
    click(pg.get_by_role("button", name="문제 은행에 저장"))
    pause(1.6)
    click(pg.get_by_role("link", name="문제 은행"))
    pg.locator(".filters").wait_for()
    cap("학교, 학년, 난이도, 유형으로 찾아 PDF로 묶습니다")
    pause(1.2)
    for lab, v in (("모든 학교", "한빛고"), ("모든 난이도", "하")):
        move(pg.get_by_label(lab))
        pg.get_by_label(lab).select_option(label=v)
        pause(1.2)
    click(pg.get_by_role("button", name="모두 선택"))
    pause(1.8)

    # 5. 수업 자료
    click(pg.get_by_role("link", name="수업 자료"))
    pg.locator("#op").wait_for()
    cap("지문을 고르면 교사용·학생용 수업 자료를 만듭니다")
    pg.locator("#op option").nth(1).wait_for(state="attached")
    pg.locator("#op").select_option(label="도시 열섬")
    pause(1.2)
    click(pg.locator("#mkmat"))
    pg.locator("#progress").wait_for()
    cap("단락마다 해설과 빈칸, 어휘, 확인 문제를 만듭니다", "6배속")
    speed(6)
    t = time.time()
    while "#material/" not in pg.url:
        pause(2)
        if time.time() - t > 900:
            raise SystemExit("수업 자료가 15분을 넘음")
    report["material_sec"] = round(time.time() - t)
    speed(1)
    cap("선생님이 바로 고칠 수 있고, PDF와 워드로 내려받습니다")
    pause(2)
    pg.mouse.move(800, 600)
    wheel(650)
    pause(.8)
    mid = pg.url.split("/")[-1]
    for who, ko in (("teacher", "교사용: 설명과 모범 답안이 들어갑니다"), ("student", "학생용: 핵심 낱말이 빈칸으로 바뀝니다")):
        r = ctx.request.get(f"{BASE}/api/materials/{mid}/{who}.pdf", timeout=120000)
        (OUT / f"sample_{who}.pdf").write_bytes(r.body())
        (OUT / f"sample_{who}.docx").write_bytes(ctx.request.get(f"{BASE}/api/materials/{mid}/{who}.docx").body())
        show_pdf(r, ko + " ({p}/{n}쪽)", 1)

    # 6. 설정
    click(pg.get_by_role("link", name="AI 설정"))
    pg.locator(".prof").wait_for()
    cap("로컬, 클라우드, 혼합 구성을 설정에서 고릅니다")
    pause(2.6)
    wheel(400)
    cap("지금까지의 작업은 모두 이 PC의 로컬 AI로 처리했습니다. 사용료 0원")
    pause(3.2)
    report["usage"] = ctx.request.get(BASE + "/api/usage").json()
    report["errors"] = errs
    cdp.send("Page.stopScreencast")
    end = time.time()
    br.close()

# ---- 합치기: 프레임 간격을 배속으로 나눈다 ----
marks.append((end, 1))


def played(t):
    s = 0.0
    for (a, x), (b, _) in zip(marks, marks[1:]):
        if t > a:
            s += (min(t, b) - a) / x
    return s


lines, last = [], None
for (t, f), nxt in zip(frames, frames[1:] + [(end, None)]):
    dur = played(nxt[0]) - played(t)
    if dur < 0.0005:
        continue
    lines.append(f"file '{(FR / f).as_posix()}'\nduration {dur:.4f}")
    last = f
(OUT / "list.txt").write_text("\n".join(lines) + f"\nfile '{(FR / last).as_posix()}'\n", "utf-8")
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(OUT / "list.txt"), "-vf",
                f"fps=25,scale={W}:{H}:flags=lanczos,format=yuv420p", "-c:v", "libx264", "-crf", "22", "-preset", "slow", "-movflags", "+faststart",
                str(OUT / "demo.mp4")], check=True)
report["video_sec"] = round(played(end))
(OUT / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
print(json.dumps(report, ensure_ascii=False, indent=1))
