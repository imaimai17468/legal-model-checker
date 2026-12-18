"""Draw the Open Graph image of the explainer page (1200x630) from the worked example.

The amounts come from the concrete evaluator, like the page itself.  The image is committed under
``site-assets/`` because drawing it needs Pillow and a Japanese font (Hiragino on macOS), which the
Pages workflow does not have.

Usage:  uv run --with pillow python tools/build_og_image.py
"""

from __future__ import annotations

import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

from lmc.evaluator.concrete import evaluate
from lmc.model.loader import load_model

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "site-assets/og-image.png"
FONT_DIR = Path("/System/Library/Fonts")
W, H = 1200, 630
PAGE, INK, INK2, GRID = "#f9f9f7", "#0b0b0b", "#52514e", "#e1e0d9"
PAID, PENSION = "#2a78d6", "#eb6834"


def font(weight: int, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONT_DIR / f"ヒラギノ角ゴシック W{weight}.ttc"), size)


def amounts() -> list[tuple[str, int, int]]:
    case = json.loads((ROOT / "examples/child-support/case-dbp-mother.json").read_text("utf-8"))["inputs"]
    rows = []
    for label, name in (("改正前", "before"), ("改正後", "after")):
        model = load_model(ROOT / f"models/child-support/{name}-2021-03.json")
        v = evaluate(model, {k: x for k, x in case.items() if k in model.inputs}).values
        paid = int(v["monthly_amount"])
        rows.append((label, paid, int(v["allowance_amount"]) - paid))
    return rows


def main() -> int:
    img = Image.new("RGB", (W, H), PAGE)
    d = ImageDraw.Draw(img)
    x0 = 72
    d.text((x0, 64), "法令の形式検証を", font=font(7, 60), fill=INK)
    d.text((x0, 140), "条文の意味まで含めて試す", font=font(7, 60), fill=INK)
    d.text((x0, 232), "児童扶養手当法の2021年改正（障害基礎年金との併給調整）を形式モデル化し、Z3 で検証",
           font=font(4, 24), fill=INK2)
    d.line((x0, 290, W - x0, 290), fill=GRID, width=2)

    rows = amounts()
    total = rows[0][1] + rows[0][2]
    bar_x, bar_w, bar_h = x0 + 120, W - x0 - (x0 + 120), 56
    for i, (label, paid, stopped) in enumerate(rows):
        y = 330 + i * 96
        d.text((x0, y + 12), label, font=font(6, 28), fill=INK)
        x = bar_x
        for val, color in ((paid, PAID), (stopped, PENSION)):
            if val <= 0:
                continue
            w = bar_w * val / total
            d.rounded_rectangle((x, y, x + w - 3, y + bar_h), radius=6, fill=color)
            d.text((x + 16, y + 12), f"{val:,}円", font=font(6, 28), fill="#ffffff")
            x += w
    ly = 540
    for i, (name, color) in enumerate((("支給される額", PAID), ("年金による減額", PENSION))):
        lx = bar_x + i * 260
        d.rounded_rectangle((lx, ly + 6, lx + 20, ly + 26), radius=4, fill=color)
        d.text((lx + 30, ly), name, font=font(4, 22), fill=INK2)
    d.text((W - x0, ly), "手当月額（架空の事例）", font=font(4, 22), fill=INK2, anchor="ra")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT, optimize=True)
    print(f"wrote {OUT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
