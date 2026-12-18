"""Draw the Open Graph image of the explainer page (1200x630): the title and one short line.

The image is committed under ``site-assets/`` because drawing it needs Pillow and a Japanese font
(Hiragino on macOS), which the Pages workflow does not have.

Usage:  uv run --with pillow python tools/build_og_image.py
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
SUBTITLE = "児童扶養手当法の2021年改正を Z3 で検証"
OUT = ROOT / "site-assets/og-image.png"
FONT_DIR = Path("/System/Library/Fonts")
W, H, MARGIN = 1200, 630, 80
PAGE, INK, INK2 = "#f9f9f7", "#0b0b0b", "#52514e"


def font(weight: int, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / f"ヒラギノ角ゴシック W{weight}.ttc"), size)


def wrap(text: str, f: ImageFont.FreeTypeFont, width: int) -> list[str]:
    """Break Japanese text by characters, keeping closing punctuation off line starts."""
    lines, cur = [], ""
    for ch in text:
        if f.getlength(cur + ch) > width and cur and ch not in "、。）」":
            lines.append(cur)
            cur = ""
        cur += ch
    return [*lines, cur] if cur else lines


def page_title() -> str:
    spec = importlib.util.spec_from_file_location("build_site", ROOT / "tools/build_site.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    title: str = mod.TITLE
    return title


def main() -> int:
    title = page_title()
    img = Image.new("RGB", (W, H), PAGE)
    d = ImageDraw.Draw(img)
    tf, df = font(7, 76), font(4, 34)
    # Break the title after its first phrase rather than wherever the width runs out.
    head, sep, rest = title.partition("を")
    t_lines = [head + sep, rest] if sep else wrap(title, tf, W - 2 * MARGIN)
    d_lines = [SUBTITLE]
    block = len(t_lines) * 100 + 36 + len(d_lines) * 50
    y = (H - block) // 2
    for line in t_lines:
        d.text((MARGIN, y), line, font=tf, fill=INK)
        y += 100
    y += 36
    for line in d_lines:
        d.text((MARGIN, y), line, font=df, fill=INK2)
        y += 50
    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT, optimize=True)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
