"""Record docs/demo.gif from the real output of planmargin.

Usage:  python scripts/demo_gif.py      (needs Pillow and planmargin installed)

Every command below really runs inside examples/, and its colored output is
drawn frame by frame in a fake terminal window.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"

# (what the viewer sees typed, what actually runs); None runs nothing, "clear" clears
DEMO = [
    ("# Snap & Price: $9 Pro plan, a vision model and 2 web searches per scan", None),
    ("planmargin check plan.toml", "planmargin check plan.toml --color always"),
    ("clear", "clear"),
    ("# a month of real usage from the Anthropic, OpenAI and Gemini APIs", None),
    (
        "planmargin logs usage.jsonl --plan plan.toml",
        "planmargin logs usage.jsonl --plan plan.toml --color always",
    ),
]

WIDTH, HEIGHT = 1040, 640
MARGIN, LINE, SIZE = 22, 22, 16
BG, FG, PROMPT, GRAY = (24, 26, 33), (230, 232, 238), (126, 211, 133), (140, 146, 160)
ANSI = {
    "2": (140, 146, 160),
    "31": (240, 113, 120),
    "32": (126, 211, 133),
    "33": (236, 196, 107),
    "36": (110, 200, 230),
}
FONTS = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/System/Library/Fonts/Menlo.ttc",
    "C:/Windows/Fonts/consola.ttf",
]
ESCAPE = re.compile(r"\033\[([0-9;]*)m")

Span = tuple[str, tuple[int, int, int]]


def font() -> ImageFont.ImageFont:
    for path in FONTS:
        if Path(path).exists():
            return ImageFont.truetype(path, SIZE)
    return ImageFont.load_default()


def spans(line: str, default=FG) -> list[Span]:
    """Split a line with ANSI color codes into (text, rgb) pieces."""
    out: list[Span] = []
    color, pos = default, 0
    for match in ESCAPE.finditer(line):
        if match.start() > pos:
            out.append((line[pos : match.start()], color))
        codes = [c for c in match.group(1).split(";") if c and c not in ("0", "1")]
        color = ANSI.get(codes[-1], default) if codes else default
        pos = match.end()
    if pos < len(line):
        out.append((line[pos:], color))
    return out


def execute(command: str) -> list[str]:
    env = dict(os.environ, PYTHONUTF8="1")
    env.pop("NO_COLOR", None)
    result = subprocess.run(
        command, shell=True, cwd=EXAMPLES, env=env, capture_output=True, text=True, encoding="utf-8"
    )
    return (result.stdout + result.stderr).rstrip("\n").splitlines()


def frame(screen: list[list[Span]], fnt, cursor: bool) -> Image.Image:
    img = Image.new("RGB", (WIDTH, HEIGHT), BG)
    draw = ImageDraw.Draw(img)
    for i, dot in enumerate([(255, 95, 86), (255, 189, 46), (39, 201, 63)]):
        draw.ellipse((MARGIN + i * 22, 12, MARGIN + i * 22 + 12, 24), fill=dot)
    visible = screen[-((HEIGHT - 52) // LINE) :]
    y = 44
    x = MARGIN
    for line in visible:
        x = MARGIN
        for text, color in line:
            draw.text((x, y), text, font=fnt, fill=color)
            x += fnt.getlength(text)
        y += LINE
    if cursor and visible:
        draw.rectangle((x + 2, y - LINE + 3, x + 11, y - 3), fill=GRAY)
    return img


def main() -> None:
    fnt = font()
    frames: list[Image.Image] = []
    durations: list[int] = []
    screen: list[list[Span]] = []

    def snap(cursor: bool, ms: int) -> None:
        frames.append(frame(screen, fnt, cursor))
        durations.append(ms)

    for shown, actual in DEMO:
        if actual == "clear":
            screen.clear()
            continue
        is_comment = actual is None
        color = GRAY if is_comment else FG
        screen.append([("$ ", PROMPT)])
        snap(True, 400)
        step = 2
        for i in range(step, len(shown) + step, step):
            screen[-1] = [("$ ", PROMPT), (shown[:i], color)]
            snap(True, 40)
        snap(True, 400)
        if not is_comment:
            screen.extend(spans(line) for line in execute(actual))
            screen.append([])
            snap(False, 7000)
    screen.append([("$ ", PROMPT)])
    snap(True, 1500)

    target = ROOT / "docs" / "demo.gif"
    target.parent.mkdir(exist_ok=True)
    palette = [f.quantize(colors=128, method=Image.Quantize.MEDIANCUT) for f in frames]
    palette[0].save(
        target, save_all=True, append_images=palette[1:], duration=durations, loop=0, optimize=True
    )
    print(f"{target} ({target.stat().st_size // 1024} KB, {len(frames)} frames)", file=sys.stderr)


if __name__ == "__main__":
    main()
