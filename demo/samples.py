"""시연용 지문. 독서 지문은 시연을 위해 새로 쓴 글, 문학 지문은 저작권이 끝난 작품이다."""

HEAT = """도시 열섬은 도심의 기온이 주변 교외보다 높게 나타나는 현상이다. 이 현상의 주된 원인은 지표면의 성질 차이에 있다. 흙과 풀로 덮인 교외에서는 햇빛을 받으면 수분이 증발하면서 주변의 열을 빼앗는다. 반면 아스팔트와 콘크리트로 덮인 도심에서는 증발할 수분이 적어, 흡수된 열이 대부분 지표면에 저장된다.

저장된 열은 해가 진 뒤에 천천히 방출된다. 이 때문에 도심과 교외의 기온 차이는 한낮보다 밤에 더 크게 나타난다. 높은 건물이 빽빽한 지역에서는 건물 벽이 방출된 열을 서로 흡수하고 되돌려 보내므로 열이 하늘로 빠져나가기 어렵다. 또한 건물은 바람의 속도를 늦추어 더운 공기가 흩어지는 것을 방해한다.

열섬을 줄이는 방법은 크게 두 가지이다. 하나는 증발을 늘리는 방법으로, 옥상에 식물을 심거나 빗물이 스며드는 포장재를 쓰는 것이다. 다른 하나는 햇빛을 더 많이 반사하는 방법으로, 지붕을 밝은 색으로 칠하는 것이 대표적이다. 밝은 지붕은 설치 비용이 낮지만, 겨울에는 난방에 필요한 열까지 반사한다는 한계가 있다. 이와 달리 옥상 식물은 비용이 많이 들지만 겨울에 단열 효과를 낸다.

따라서 어떤 방법을 고를지는 지역의 기후에 따라 달라진다. 냉방이 필요한 기간이 긴 지역에서는 밝은 지붕이 유리하고, 겨울이 길고 추운 지역에서는 옥상 식물이 더 알맞다."""

AZALEA = """나 보기가 역겨워
가실 때에는
말없이 고이 보내 드리우리다

영변에 약산
진달래꽃
아름 따다 가실 길에 뿌리우리다

가시는 걸음걸음
놓인 그 꽃을
사뿐히 즈려밟고 가시옵소서

나 보기가 역겨워
가실 때에는
죽어도 아니 눈물 흘리우리다"""


def font(size, bold=False):
    from PIL import ImageFont
    return ImageFont.truetype("C:/Windows/Fonts/" + ("malgunbd.ttf" if bold else "malgun.ttf"), size)


def chart():
    from PIL import Image, ImageDraw
    im = Image.new("RGB", (760, 400), "white")
    d = ImageDraw.Draw(im)
    d.text((170, 14), "[자료] 여름철 도심과 교외의 기온(℃)", font=font(24, True), fill="black")
    pts = [("6시", 24, 21), ("10시", 28, 27), ("14시", 33, 32), ("18시", 31, 28), ("22시", 29, 24)]
    y = lambda v: 340 - (v - 18) * 17
    for v in (20, 25, 30):
        d.line((80, y(v), 730, y(v)), fill="#cccccc")
        d.text((40, y(v) - 12), str(v), font=font(19), fill="black")
    for k, col in ((1, "#222222"), (2, "#888888")):
        xy = [(130 + i * 135, y(p[k])) for i, p in enumerate(pts)]
        d.line(xy, fill=col, width=4)
        for (x, yy), p in zip(xy, pts):
            d.ellipse((x - 6, yy - 6, x + 6, yy + 6), fill=col)
            d.text((x - 10, yy - 34 if k == 1 else yy + 8), str(p[k]), font=font(18), fill="black")
    for i, p in enumerate(pts):
        d.text((108 + i * 135, 358), p[0], font=font(19), fill="black")
    d.line((560, 72, 600, 72), fill="#222222", width=4)
    d.text((608, 58), "도심", font=font(18), fill="black")
    d.line((660, 72, 695, 72), fill="#888888", width=4)
    d.text((700, 58), "교외", font=font(18), fill="black")
    return im


def scan():
    """도표가 들어간 시험지 캡처 이미지(글자 인식 시연용)"""
    from PIL import Image, ImageDraw
    W, H = 1040, 1500
    im = Image.new("RGB", (W, H), "#fdfdfb")
    d = ImageDraw.Draw(im)
    f, y = font(25), 40
    for para in HEAT.split("\n\n"):
        line = "　"
        for word in para.split(" "):
            if d.textlength(line + word, font=f) > W - 100:
                d.text((50, y), line, font=f, fill="#111")
                y += 41
                line = ""
            line += word + " "
        d.text((50, y), line, font=f, fill="#111")
        y += 41
    y += 12
    im.paste(chart().resize((684, 360)), (178, y))
    return im.crop((0, 0, W, y + 390)), (178, y, 684, 360)
