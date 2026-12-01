"""생성 구간(8배속)을 3배 더 줄여 24배속으로 만들고, 화면의 배속 표시도 24배속으로 바꾼다."""
import json
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from demo import samples  # noqa: E402

OUT = Path(__file__).resolve().parent / "out"
W, H = 1600, 900
FPS = 5
raw = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", str(OUT / "demo.mp4"), "-vf", f"fps={FPS},crop=520:60:1080:838",
                      "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
n = len(raw) // (520 * 60 * 3)
yellow = []
for k in range(n):
    im = Image.frombytes("RGB", (520, 60), raw[k * 520 * 60 * 3:(k + 1) * 520 * 60 * 3])
    xs = [i % 520 for i, (r, g, b) in enumerate(im.get_flattened_data()) if r > 190 and g > 150 and b < 140]
    yellow.append(min(xs) if len(xs) > 40 else None)
runs, start = [], None
for k, v in enumerate(yellow + [None]):
    if v is not None and start is None:
        start = k
    if v is None and start is not None:
        runs.append((start / FPS, k / FPS))
        start = None
print("배속 표시 구간:", runs)
a, b = max(runs, key=lambda r: r[1] - r[0])
a, b = a + 0.6, b - 0.4
rep = json.loads((OUT / "report.json").read_text("utf-8"))
m, s = divmod(rep["gen_sec"], 60)
tag = Image.new("RGB", (620, 60), "#0d241d")
d = ImageDraw.Draw(tag)
d.text((586, 30), f"24배속 · 실제 총 {m}분 {s}초", font=samples.font(22, True), fill="#f4cf6b", anchor="rm")
tag.save(OUT / "tag.png")
fc = (f"[0:v]trim=0:{a},setpts=PTS-STARTPTS[x];[0:v]trim={a}:{b},setpts=(PTS-STARTPTS)/3[y0];[y0][1:v]overlay={W - 620}:{H - 62}[y];"
      f"[0:v]trim={b},setpts=PTS-STARTPTS[z];[x][y][z]concat=n=3:v=1,fps=25,format=yuv420p[o]")
subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(OUT / "demo.mp4"), "-i", str(OUT / "tag.png"), "-filter_complex", fc, "-map", "[o]",
                "-c:v", "libx264", "-crf", "23", "-preset", "slow", "-movflags", "+faststart", str(OUT / "demo_final.mp4")], check=True)
print("생성 구간", a, b)
