"""Keyframe contact sheet from a finished MP4, one frame per motion-use shot midpoint.

Usage: python3 storyboard.py FILM.mp4 film.json OUT.jpg [--title TEXT] [--font PATH.ttf]
Captions use the shot id and the start of its narration; pass a CJK font for Chinese.
"""
import argparse
import json
import math
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def caption_text(narration):
    """Subtitle text of a shot's narration: plain string, {"say","text"}, or either per language."""
    while isinstance(narration, dict):
        narration = narration.get("text") if "text" in narration else next(iter(narration.values()), "")
    return narration or ""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("film")
    ap.add_argument("out")
    ap.add_argument("--title", default="")
    ap.add_argument("--font")
    ap.add_argument("--cols", type=int, default=3)
    a = ap.parse_args()

    film = json.loads(Path(a.film).read_text())
    picks = []
    for shot in film["shots"]:  # retimed film: every shot has numeric start/end
        text = caption_text(shot.get("narration"))
        picks.append(((shot["start"] + shot["end"]) / 2, shot["id"], text[:28]))

    font = (lambda size: ImageFont.truetype(a.font, size)) if a.font else (lambda size: ImageFont.load_default())
    title_font, cap_font = font(30), font(24)
    tw, th, pad, cap = 1280, 720, 28, 100
    rows = math.ceil(len(picks) / a.cols)
    sheet = Image.new("RGB", (a.cols * tw + (a.cols + 1) * pad, rows * (th + cap + pad) + pad + 60), "#070D14")
    draw = ImageDraw.Draw(sheet)
    draw.text((pad, 18), a.title, font=title_font, fill="#E8F1F8")
    tmp = Path(tempfile.mkdtemp())
    for i, (at, sid, note) in enumerate(picks):
        png = tmp / f"{i:02}.png"
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{at:.2f}", "-i", a.video,
                        "-frames:v", "1", "-vf", f"scale={tw}:{th}", str(png)], check=True)
        x, y = pad + (i % a.cols) * (tw + pad), 60 + pad + (i // a.cols) * (th + cap + pad)
        sheet.paste(Image.open(png), (x, y))
        m, s = divmod(at, 60)
        draw.text((x, y + th + 10), f"{int(m):02}:{s:04.1f} · {sid}", font=cap_font, fill="#38D6E8")
        draw.text((x, y + th + 50), note, font=cap_font, fill="#E8F1F8")
    sheet.save(a.out, quality=88)
    print(a.out, sheet.size)


if __name__ == "__main__":
    main()
