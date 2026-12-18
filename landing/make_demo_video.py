"""Render the landing demo video and poster from mock data only.

Six scenes, five seconds each, 1280 by 720. Every company and score
is fictional and labelled as mock data on screen. Needs Pillow and
ffmpeg. Run from the repo root:

    python landing/make_demo_video.py
"""

from __future__ import annotations

import os
import subprocess
import tempfile

from PIL import Image, ImageDraw, ImageFont

W, H = 1280, 720
BG, INK, MUTED, LINE, CARD, ACCENT = (
    (251, 250, 247), (22, 21, 15), (92, 89, 78), (228, 224, 211),
    (255, 255, 255), (29, 111, 66))

SCENES = [
    ("Just Hire Me", "Run your job hunt from your own AI agent.",
     "Mock data. No real applications, no real people."),
    ("1. Hunt", "Fresh roles first. Posted under 24 hours leads.",
     "Northwind Labs (fictional) · Senior Product Manager, Platform"),
    ("2. Score fit", "Every score shows its reasons.",
     "Fit 86 · title match, platform proof points, pay clears your floor"),
    ("3. Check eligibility", "A remote job that excludes your country is flagged early.",
     "Sample Health (fictional) · EU only · flagged for your call"),
    ("4. Tailor and check", "Your CV keeps its design. The checklist gates every send.",
     "One-page cover letter · right files · truthful answers only"),
    ("5. You approve", "Nothing is sent until you say so.",
     "Automatic applications ship OFF. You turn them on, or nobody does."),
]


def font(size: int, bold: bool = False):
    names = ["DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
             "NotoSans-Bold.ttf" if bold else "NotoSans-Regular.ttf"]
    for base in ("/usr/share/fonts/truetype/dejavu",
                 "/usr/share/fonts/truetype/noto"):
        for name in names:
            path = os.path.join(base, name)
            if os.path.exists(path):
                return ImageFont.truetype(path, size)
    return ImageFont.load_default()


def wrap(draw, text, fnt, width):
    lines, current = [], ""
    for word in text.split():
        trial = (current + " " + word).strip()
        if draw.textlength(trial, font=fnt) <= width:
            current = trial
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def scene(index: int, title: str, sub: str, card_text: str) -> Image.Image:
    img = Image.new("RGB", (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 10], fill=ACCENT)
    d.text((80, 64), "JUST HIRE ME · MOCK DEMO", font=font(24, True),
           fill=ACCENT)
    y = 150
    for line in wrap(d, title, font(72, True), W - 160):
        d.text((80, y), line, font=font(72, True), fill=INK)
        y += 86
    for line in wrap(d, sub, font(36), W - 160):
        d.text((80, y + 10), line, font=font(36), fill=MUTED)
        y += 48
    d.rounded_rectangle([80, 520, W - 80, 640], radius=18, fill=CARD,
                        outline=LINE, width=2)
    cy = 548
    for line in wrap(d, card_text, font(30), W - 240):
        d.text((112, cy), line, font=font(30), fill=INK)
        cy += 40
    d.text((80, 672), f"{index + 1} / {len(SCENES)}",
           font=font(22), fill=MUTED)
    return img


def main() -> None:
    here = os.path.dirname(os.path.abspath(__file__))
    frames = [scene(i, *s) for i, s in enumerate(SCENES)]
    frames[0].save(os.path.join(here, "demo-poster.jpg"), quality=88)
    with tempfile.TemporaryDirectory() as tmp:
        for i, frame in enumerate(frames):
            frame.save(os.path.join(tmp, f"scene{i}.png"))
        # 5 seconds per scene, 1 second crossfade between scenes.
        inputs, filters = [], []
        for i in range(len(frames)):
            inputs += ["-loop", "1", "-t", "5", "-i",
                       os.path.join(tmp, f"scene{i}.png")]
            filters.append(f"[{i}:v]fps=24,format=yuv420p[v{i}]")
        chain, prev = [], "v0"
        for i in range(1, len(frames)):
            offset = i * 4
            chain.append(f"[{prev}][v{i}]xfade=transition=fade:"
                         f"duration=1:offset={offset}[x{i}]")
            prev = f"x{i}"
        subprocess.run(
            ["ffmpeg", "-y", *inputs, "-filter_complex",
             ";".join(filters + chain), "-map", f"[{prev}]",
             "-c:v", "libx264", "-crf", "23", "-movflags", "+faststart",
             os.path.join(here, "demo-video.mp4")],
            check=True, capture_output=True, text=True)
    print("wrote demo-video.mp4 and demo-poster.jpg")


if __name__ == "__main__":
    main()
