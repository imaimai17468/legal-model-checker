"""Build the public explainer page (GitHub Pages) from the verification artifacts.

Every number on the page comes from the golden results under ``reports/golden/`` or from
running the concrete evaluator on the committed models.  Nothing is typed in by hand, so the
page follows the models when they change.

Usage:  uv run python tools/build_site.py [--out site]
"""

from __future__ import annotations

import argparse
import html
import json
import shutil
import subprocess
from pathlib import Path
from typing import Any

from lmc.evaluator.concrete import evaluate
from lmc.model.loader import Model, load_model

ROOT = Path(__file__).resolve().parents[1]
REPO_URL = "https://github.com/imaimai17468/legal-model-checker"
SITE_URL = "https://imaimai17468.github.io/legal-model-checker/"
OG_IMAGE = "og-image.png"  # drawn by tools/build_og_image.py

STATUS_PLAIN = {
    "PROPERTY_HOLDS": "成り立つ",
    "COUNTEREXAMPLE": "成り立たない事例がある",
    "WITNESS": "該当する事例がある",
    "NO_WITNESS": "該当する事例はない",
    "VACUOUS": "前提を満たす入力がない",
    "INCONCLUSIVE": "判定できなかった",
    "UNSUPPORTED": "このモードでは対象外",
    "BLOCKED": "資料不足で判定しない",
    "ENGINE_MISMATCH": "エンジンの不整合",
}

SUITES = [
    "child-support-amendment-controlled.json",
    "child-support-after-temporal.json",
    "child-support-after-structural.json",
    "child-support-before-structural.json",
    "child-support-after-multi-child.json",
    "child-support-before-multi-child.json",
]


def esc(s: Any) -> str:
    return html.escape(str(s))


def yen(n: int) -> str:
    return f"{n:,}"


def golden(name: str) -> list[dict[str, Any]]:
    data: dict[str, Any] = json.loads((ROOT / "reports/golden" / name).read_text("utf-8"))
    results: list[dict[str, Any]] = data["results"]
    return results


def result(name: str, check_id: str) -> dict[str, Any]:
    return next(r for r in golden(name) if r["check_id"] == check_id)


def run(model: Model, inputs: dict[str, Any]) -> dict[str, Any]:
    inputs = {k: v for k, v in inputs.items() if k in model.inputs}
    res = evaluate(model, inputs)
    if not res.ok or not res.domain_ok or res.diagnostics:
        raise SystemExit(f"example outside the model domain: {res.input_errors} "
                         f"{res.domain_violations} {res.diagnostics}")
    return res.values


# --- figures -----------------------------------------------------------------------------------
# Bars are HTML so that they reflow on phones; only the income curve is SVG.

SEG_NAMES = {"paid": "支給される額", "pension": "年金による減額", "income": "所得による停止"}


def split_amount(v: dict[str, Any]) -> list[tuple[str, int]]:
    """Full allowance = paid + cut for the pension + cut for income (all monthly)."""
    allowance = int(v["allowance_amount"])
    after_income = int(v["amount_after_income"])
    paid = int(v["monthly_amount"])
    return [("paid", paid), ("pension", after_income - paid), ("income", allowance - after_income)]


def legend(classes: list[str]) -> str:
    return '<div class="legend">' + "".join(
        f'<span><i class="sw {c}"></i>{SEG_NAMES[c]}</span>' for c in classes) + "</div>"


def stack_figure(rows: list[tuple[str, list[tuple[str, int]]]], scale: int) -> str:
    """One bar per row on a shared scale, split into paid / pension / income parts."""
    used = [c for c in SEG_NAMES if any(c == k and v > 0 for _, segs in rows for k, v in segs)]
    out = [legend(used), '<div class="bars">']
    for label, segs in rows:
        total = sum(v for _, v in segs)
        paid = dict(segs).get("paid", 0)
        out.append(f'<div class="bar-row"><div class="bar-head"><span>{esc(label)}</span>'
                   f'<span class="bar-val">支給 <b>{yen(paid)}</b>円 / 手当額 {yen(total)}円</span></div>'
                   '<div class="track">')
        for cls, val in segs:
            if val <= 0:
                continue
            pct = 100 * val / scale
            text = f"<em>{yen(val)}</em>" if pct >= 14 else ""
            out.append(f'<span class="seg {cls}" style="width:calc({pct:.3f}% - 2px)" '
                       f'title="{esc(label)}: {SEG_NAMES[cls]} {yen(val)}円">{text}</span>')
        out.append("</div></div>")
    out.append("</div>")
    return "".join(out)


def level_figure(rows: list[tuple[str, int, str]], scale: int, line: int, line_label: str) -> str:
    """Single bars against one threshold line."""
    pos = 100 * line / scale
    out = ['<div class="bars levels">']
    for label, val, cls in rows:
        out.append(f'<div class="bar-row"><div class="bar-head"><span>{esc(label)}</span>'
                   f'<span class="bar-val"><b>{yen(val)}</b>円</span></div>'
                   f'<div class="track"><span class="seg {cls}" style="width:{100 * val / scale:.3f}%" '
                   f'title="{esc(label)} {yen(val)}円"></span>'
                   f'<span class="rule" style="left:{pos:.3f}%"></span></div></div>')
    out.append(f'<div class="rule-label" style="padding-left:{pos:.3f}%">{esc(line_label)}</div></div>')
    return "".join(out)


def detect_figure(rows: list[tuple[str, int, str]]) -> str:
    """Whether some hypothesis changed its result for each deliberately wrong model."""
    out = ['<ul class="detect">']
    for label, n, example in rows:
        chip = ('<span class="chip">検出した</span>' if n else
                '<span class="chip miss">検出しなかった</span>')
        note = (f"例: {esc(example)}" if n else "この入力領域では計算結果が変わらない誤りである")
        out.append(f'<li><div class="detect-head"><span>{esc(label)}</span>{chip}</div>'
                   f'<div class="detect-note">{note}</div></li>')
    out.append("</ul>")
    return "".join(out)


def curve_points(model: Model, base: dict[str, Any], x_max: int) -> list[tuple[int, int]]:
    """(statutory income amount, amount after the income restriction) for one household."""
    pts: dict[int, int] = {}
    flat = int(model.constants["flat_deduction"].value)
    for x in range(0, x_max + 1, 5000):
        v = run(model, {**base, "claimant_total_income_2019": x + flat})
        pts[int(v["income_amount"])] = int(v["amount_after_income"])
    return sorted(pts.items())


def income_curve(pts: list[tuple[int, int]], marks: list[dict[str, Any]], x_max: int, sub: int,
                 sub_label: str) -> str:
    """Two renderings of the same curve: wide (desktop) and narrow (phone)."""
    return (curve_svg(pts, marks, x_max, sub, sub_label, "wide", 640, 300, 64, 24, 500000)
            + curve_svg(pts, marks, x_max, sub, sub_label, "narrow", 360, 320, 44, 12, 1000000))


def curve_svg(pts: list[tuple[int, int]], marks: list[dict[str, Any]], x_max: int, sub: int,
              sub_label: str, variant: str, w: int, h: int, ml: int, mr: int, x_step: int) -> str:
    mt, mb = 28, 52
    pw, ph = w - ml - mr, h - mt - mb
    y_max = 45000

    def sx(x: float) -> float:
        return ml + pw * x / x_max

    def sy(y: float) -> float:
        return mt + ph * (1 - y / y_max)

    out = [f'<svg class="fig curve {variant}" viewBox="0 0 {w} {h}" role="img" '
           f'aria-label="所得の額と所得による停止後の額の関係" data-xmax="{x_max}" data-sub="{sub}" '
           f'data-ml="{ml}" data-pw="{pw}">']
    for yv in (0, 10000, 20000, 30000, 40000):
        out.append(f'<line class="grid" x1="{ml}" x2="{w - mr}" y1="{sy(yv):.1f}" y2="{sy(yv):.1f}"/>')
        out.append(f'<text class="tick" x="{ml - 8}" y="{sy(yv) + 4:.1f}" text-anchor="end">'
                   f'{yv // 10000 if yv else 0}{"万" if yv else ""}</text>')
    for xv in range(0, x_max + 1, x_step):
        out.append(f'<text class="tick" x="{sx(xv):.1f}" y="{h - mb + 18}" text-anchor="middle">'
                   f'{xv // 10000}万</text>')
    out.append(f'<text class="tick" x="{ml + pw}" y="{h - 6}" text-anchor="end">所得の額（円／年）</text>')
    out.append(f'<text class="tick" x="0" y="{mt - 14}">所得による停止後の額（円／月）</text>')
    # The amount paid is the part of the curve above the line (施行令第6条の4).
    out.append(f'<line class="sub" x1="{ml}" x2="{w - mr}" y1="{sy(sub):.1f}" y2="{sy(sub):.1f}"/>')
    out.append(f'<text class="annot sub-label" x="{ml + 6}" y="{sy(sub) + 16:.1f}">'
               f'{esc(sub_label)}</text>')
    d = []
    prev: tuple[int, int] | None = None
    for x, y in pts:
        if prev is None:
            d.append(f"M{sx(x):.1f},{sy(y):.1f}")
        else:
            if prev[1] - y > 1000:  # a jump (the full-stop limit): draw it vertical
                d.append(f"L{sx(x):.1f},{sy(prev[1]):.1f}")
            d.append(f"L{sx(x):.1f},{sy(y):.1f}")
        prev = (x, y)
    out.append(f'<path class="line" d="{" ".join(d)}"/>')
    if len(marks) == 2:
        a, b = marks
        out.append(f'<defs><marker id="arrowhead-{variant}" viewBox="0 0 10 10" refX="9" refY="5" '
                   'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
                   '<path d="M0,0 L10,5 L0,10 z" class="arrowhead"/></marker></defs>')
        out.append(f'<path class="shift" d="M{sx(a["x"]) + 8:.1f},{sy(a["y"]) - 8:.1f} '
                   f'Q{(sx(a["x"]) + sx(b["x"])) / 2:.1f},{min(sy(a["y"]), sy(b["y"])) - 40:.1f} '
                   f'{sx(b["x"]) - 4:.1f},{sy(b["y"]) - 10:.1f}" marker-end="url(#arrowhead-{variant})"/>')
    for m in marks:
        out.append(f'<circle class="mark" cx="{sx(m["x"]):.1f}" cy="{sy(m["y"]):.1f}" r="5">'
                   f'<title>{esc(m["title"])}</title></circle>')
        anchor = m.get("anchor", "start")
        dx = 10 if anchor == "start" else -10
        out.append(f'<text class="annot" x="{sx(m["x"]) + dx:.1f}" y="{sy(m["y"]) + m.get("dy", -10):.1f}" '
                   f'text-anchor="{anchor}">{esc(m["label"])}</text>')
    out.append(f'<line class="cross" x1="0" x2="0" y1="{mt}" y2="{mt + ph}" visibility="hidden"/>')
    out.append(f'<rect class="hit" x="{ml}" y="{mt}" width="{pw}" height="{ph}"/>')
    out.append("</svg>")
    return "".join(out)


# --- page --------------------------------------------------------------------------------------

# Triage of everything the verification surfaced while building the models. This is a record of
# the work (see docs/results.md), so it is text, not a computed number.
FINDINGS = [
    ("改正前の規則の一つについて、有効となる入力が存在しない", "法令の性質",
     "障害基礎年金の額が常に手当額を上回るためである。公式Q&Aの説明と一致したので、結果として扱った"),
    ("存在しない月（2021年0月）を含む解が得られた", "モデルの誤り",
     "支給対象月が実在する年月であるという領域制約が欠けていた。制約を追加した"),
    ("経過措置の支給開始月に関する仮説に反例が得られた", "仮説の記述の不足",
     "附則は支給開始月を要件該当日と受給権取得日のいずれか遅い日の属する月の翌月と定める。仮説に前提を追加した"),
    ("相殺の事例で、非課税年金に係る所得の額が障害基礎年金のみでは生じない大きさであった", "入力の制約の不足",
     "外部から入力する所得の額と年金額の整合を制約していなかった。上限を設けても同種の事例が得られることを確認し、未解決事項に記録した"),
    ("一方のモデルにのみ存在する入力を、入力領域の比較で自由変数として扱っていた", "検証プログラムの誤り",
     "当該入力を存在量化する処理に修正した"),
    ("非課税年金を所得に算入しない誤りを、いずれの仮説も検出しなかった", "検証仮説の不足",
     "誤らせたモデルによる試験で判明した。公式Q&Aを根拠に仮説を追加した"),
]


def count_replays(obj: Any) -> tuple[int, int]:
    """(reproduced, mismatched) over every replay record in a result tree."""
    ok = bad = 0
    if isinstance(obj, dict):
        rp = obj.get("replay")
        if isinstance(rp, dict) and "status" in rp:
            ok += rp["status"] == "REPRODUCED"
            bad += rp["status"] == "ENGINE_MISMATCH"
        for v in obj.values():
            a, b = count_replays(v)
            ok, bad = ok + a, bad + b
    elif isinstance(obj, list):
        for v in obj:
            a, b = count_replays(v)
            ok, bad = ok + a, bad + b
    return ok, bad


def quote_stats(models: list[Model]) -> tuple[int, int]:
    """(verified, total) distinct statutory passages quoted by the models."""
    from lmc.source.quotes import _rendered, normalize

    passages: set[tuple[str, str]] = set()
    for m in models:
        for s in m.sources.values():
            if s.get("file") and s.get("quote"):
                qs = s["quote"] if isinstance(s["quote"], list) else [s["quote"]]
                passages |= {(s["file"], q) for q in qs}
    ok = sum(1 for f, q in passages if normalize(q) in _rendered(ROOT / "sources" / f))
    return ok, len(passages)


def build(out_dir: Path) -> Path:
    before = load_model(ROOT / "models/child-support/before-2021-03.json")
    after = load_model(ROOT / "models/child-support/after-2021-03.json")
    pension = load_model(ROOT / "models/pension/dbp-fy2020.json")
    example = json.loads((ROOT / "examples/child-support/case-dbp-mother.json").read_text("utf-8"))
    case = example["inputs"]
    vb, va = run(before, case), run(after, case)
    allowance = int(after.constants["allowance_full"].value)

    # 1. The worked example, before and after.
    fig_example = stack_figure([("改正前", split_amount(vb)), ("改正後", split_amount(va))], allowance)

    # 3.1 Offset: the same household under three models.
    controlled = "child-support-amendment-controlled.json"
    offset = result(controlled, "amendment.offset-full-bounded")
    oi = offset["case"]["instances"]
    o_old, o_mid, o_new = (oi[k]["outputs"] for k in ("old", "mid", "new"))
    misc = int(oi["new"]["inputs"]["nontaxable_pension_misc_income_2019"])
    fig_offset = stack_figure([
        ("改正前", split_amount(o_old)),
        ("併給調整のみ改正後の規定（実在しない規定）", split_amount(o_mid)),
        ("改正後", split_amount(o_new)),
    ], int(o_new["allowance_amount"]))
    sub = int(o_new["pension_compared_monthly"])
    curve_base = {**oi["mid"]["inputs"], "nontaxable_pension_misc_income_2019": 0}
    x_max = max(2500000, (int(o_new["income_amount"]) // 500000 + 1) * 500000)
    pts = curve_points(after, curve_base, x_max)
    curve = income_curve(pts, [
        {"x": int(o_mid["income_amount"]), "y": int(o_mid["amount_after_income"]),
         "label": "算入しない", "anchor": "end", "dy": 22,
         "title": f"所得の額 {yen(int(o_mid['income_amount']))}円"},
        {"x": int(o_new["income_amount"]), "y": int(o_new["amount_after_income"]),
         "label": "算入する", "anchor": "start", "dy": -12,
         "title": f"所得の額 {yen(int(o_new['income_amount']))}円"},
    ], x_max, sub, f"差し引く子の加算の月額 {yen(sub)}円")
    curve_table = "".join(f"<tr><td>{yen(x)}</td><td>{yen(y)}</td></tr>" for x, y in pts)

    # 3.2 The rule with no applicable input before the amendment.
    min_pension = int(run(before, {**case, "child_maintained_by_claimant": False})["pension_compared_monthly"])
    fig_level = level_figure([
        ("手当額（全部支給、児童1人）", allowance, "paid"),
        ("障害基礎年金の月額相当（子の加算なし）", min_pension, "bar"),
        ("障害基礎年金の月額相当（子の加算1人）", int(vb["pension_compared_monthly"]), "bar"),
    ], 90000, allowance, "第6条の4の一部停止は年金額がこの線より左にあるときに適用される")

    # 3.3 Number of children.
    kids = [("監護等児童1人", {}),
            ("2人", {"n_children": 2, "child2_maintained_by_claimant": True}),
            ("3人", {"n_children": 3, "child2_maintained_by_claimant": True,
                    "child3_maintained_by_claimant": True})]
    kv = [run(after, {**case, **ch}) for _, ch in kids]
    fig_kids = stack_figure([(label, split_amount(v)) for (label, _), v in zip(kids, kv, strict=True)],
                            max(int(v["allowance_amount"]) for v in kv))
    margin = result("child-support-after-multi-child.json", "multi.13-2-4-margin")["case"]["instances"]
    ma, mb_ = margin["a"]["outputs"], margin["b"]["outputs"]
    fig_margin = stack_figure([("監護等児童1人", split_amount(mb_)), ("2人", split_amount(ma))],
                              int(ma["allowance_amount"]))
    multi_rows = []
    multi_before = {r["check_id"]: r for r in golden("child-support-before-multi-child.json")}
    for r in golden("child-support-after-multi-child.json"):
        if r["check_id"] == "multi.domain-nonempty":
            continue
        rb = multi_before[r["check_id"]]
        multi_rows.append(f'<tr><td>{esc(r.get("hypothesis", r["check_id"]))}</td>'
                          f'<td class="nw">{STATUS_PLAIN[rb["status"]]}</td>'
                          f'<td class="nw">{STATUS_PLAIN[r["status"]]}</td></tr>')

    # 4. Mutation analysis: deliberately wrong models and how many hypotheses noticed.
    mutation = json.loads((ROOT / "reports/mutation/summary.json").read_text("utf-8"))
    hyp = {}
    for fname in ("child-support-after-structural.json", "child-support-after-temporal.json", controlled):
        for r in golden(fname):
            hyp[r["check_id"]] = r.get("hypothesis", r["check_id"])
    order = ("amendment.official", "amendment.income", "amendment.new", "temporal.",
             "payment.", "amendment.", "monotonic.", "struct.")
    mut = []
    for m in mutation["mutants"].values():
        ids = [k.split(":", 1)[1] for k in m.get("detected_by", {})]
        first = min(ids, key=lambda c: next((i for i, p in enumerate(order) if c.startswith(p)),
                                            len(order))) if ids else ""
        mut.append((m["description"], len(ids), hyp.get(first, first)))
    mut.sort(key=lambda t: t[1] == 0)
    fig_mut = detect_figure(mut)
    mut_total = len(mut)
    mut_detected = sum(1 for _, n, _ in mut if n)

    # Reproducibility over all child-support results.
    total = met = reproduced = mismatched = 0
    for fname in SUITES:
        for r in golden(fname):
            total += 1
            met += 1 if r.get("expectation_met", True) else 0
        a, b = count_replays(golden(fname))
        reproduced, mismatched = reproduced + a, mismatched + b

    q_ok, q_total = quote_stats([before, after, pension])
    manifest = json.loads((ROOT / "sources/manifest.json").read_text("utf-8"))
    n_files = sum(len(s["laws"]) for s in manifest["snapshots"].values())
    assumptions = {a["text"] for m in (before, after) for a in m.assumptions}
    states = [s.get("review_status", "draft") for m in (before, after, pension)
              for s in m.sources.values()]
    n_expert = states.count("expert_reviewed")

    findings_rows = "".join(
        f'<tr><td>{esc(a)}</td><td class="nw"><span class="chip{" law" if b == "法令の性質" else ""}">'
        f'{esc(b)}</span></td><td>{esc(c)}</td></tr>' for a, b, c in FINDINGS)

    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"

    page = TEMPLATE.format(
        css=CSS, script=SCRIPT, repo=REPO_URL, commit=esc(commit),
        title=TITLE, description=DESCRIPTION, site=SITE_URL, og_image=OG_IMAGE,
        before_amount=yen(int(vb["monthly_amount"])), after_amount=yen(int(va["monthly_amount"])),
        allowance=yen(allowance),
        before_pension=yen(int(vb["pension_compared_monthly"])),
        after_pension=yen(int(va["pension_compared_monthly"])),
        fig_example=fig_example, fig_offset=fig_offset, fig_level=fig_level,
        fig_kids=fig_kids, fig_margin=fig_margin, fig_mut=fig_mut,
        curve=curve, curve_table=curve_table,
        misc=yen(misc),
        mid_income=yen(int(o_mid["income_amount"])), new_income=yen(int(o_new["income_amount"])),
        mid_amount=yen(int(o_mid["monthly_amount"])), new_after=yen(int(o_new["amount_after_income"])),
        sub=yen(sub),
        min_pension=yen(min_pension),
        kid_reductions="円、".join(yen(int(v["pension_compared_monthly"])) for v in kv),
        third_addition=yen(int(kv[2]["child3_addition_monthly"])),
        margin_a=yen(int(ma["monthly_amount"])), margin_b=yen(int(mb_["monthly_amount"])),
        multi_rows="".join(multi_rows),
        mut_total=mut_total, mut_detected=mut_detected,
        findings_rows=findings_rows, n_law=sum(1 for f in FINDINGS if f[1] == "法令の性質"),
        n_findings=len(FINDINGS),
        total=total, met=met, reproduced=reproduced, mismatched=mismatched,
        q_ok=q_ok, q_total=q_total, n_files=n_files, n_assumptions=len(assumptions),
        n_expert=n_expert,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "index.html"
    path.write_text(page, encoding="utf-8")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    shutil.copyfile(ROOT / "site-assets" / OG_IMAGE, out_dir / OG_IMAGE)
    return path


TITLE = "法令の形式検証を条文の意味まで含めて試す"
DESCRIPTION = ("児童扶養手当法の2021年改正（障害基礎年金との併給調整）を形式モデルとして記述し、"
               "SMT ソルバー Z3 で検証した結果。改正効果の相殺、適用される入力のない規則、"
               "監護等児童の数と手当額を図で示す。")

TEMPLATE = """<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<meta name="description" content="{description}">
<link rel="canonical" href="{site}">
<meta property="og:type" content="article">
<meta property="og:locale" content="ja_JP">
<meta property="og:site_name" content="Legal Model Checker">
<meta property="og:title" content="{title}">
<meta property="og:description" content="{description}">
<meta property="og:url" content="{site}">
<meta property="og:image" content="{site}{og_image}">
<meta property="og:image:width" content="1200">
<meta property="og:image:height" content="630">
<meta property="og:image:alt" content="障害基礎年金を受給する母の手当月額。改正前は{before_amount}円、改正後は{after_amount}円">
<meta name="twitter:card" content="summary_large_image">
<meta name="twitter:title" content="{title}">
<meta name="twitter:description" content="{description}">
<meta name="twitter:image" content="{site}{og_image}">
<style>{css}</style>
</head>
<body>
<main>
<h1>{title}</h1>
<p class="lead">2021年3月施行の児童扶養手当法の改正（障害基礎年金との併給調整の見直し）を題材に、受給要件と手当額の算定を、事実を入力すると法的効果と金額が定まる形式モデルとして記述し、入力領域全体について性質を SMT ソルバー Z3 で検証した。検証の対象は条文間の参照の整合ではなく、条文が定める金額と効果である。</p>
<p class="notice">研究目的の検証であり、個別の受給資格や金額を判断するものではない。法制実務の専門家によるレビューは受けていない。結果はモデルに記述した範囲と明示した仮定の下でのみ成り立つ。</p>

<h2>1. 対象: 子の加算のみを差し引く改正</h2>
<figure>
  <figcaption class="head">障害基礎年金2級（子の加算あり）を受給し、子1人を監護する母の2021年3月分（架空の事例、モデルによる計算値）</figcaption>
  {fig_example}
</figure>
<p>改正前は年金の月額相当 {before_pension}円が手当額 {allowance}円以上であるため全額支給停止となり、改正後は子の加算の月額相当 {after_pension}円のみを差し引く。同時に、所得制限の判定に用いる所得に非課税の公的年金給付等を算入する規定が加わった。モデルに記述した規定は児童扶養手当法第3条、第4条、第5条、第7条、第9条、第10条、第13条の2、同法施行令第2条の4、第4条、第6条の4、第6条の6、第6条の7、国民年金法第17条、第33条、第33条の2、令和2年法律第40号附則第13条である。</p>

<h2>2. 方法</h2>
<h3>2.1 検証の手順と各段の確認</h3>
<ol class="pipe">
  <li><span class="k">法令の取得</span><span class="v">{n_files}<small>ファイル</small></span><span class="d">e-Gov 法令API から改正前（2021年2月28日）と改正後（3月1日）の条文を取得し、SHA-256 で固定</span></li>
  <li><span class="k">形式モデル</span><span class="v">{q_total}<small>か所</small></span><span class="d">規則・定数・派生値が引用した原文。{q_ok}か所が固定した XML の本文と一致</span></li>
  <li><span class="k">SMT ソルバー</span><span class="v">{total}<small>件</small></span><span class="d">あらかじめ記述した検証仮説。{met}件が期待結果と一致</span></li>
  <li><span class="k">具体評価器</span><span class="v">{reproduced}<small>件</small></span><span class="d">ソルバーが返した解を SMT 変換と独立に再計算。不一致は{mismatched}件</span></li>
</ol>
<p class="note">金額は整数、率は有理数で扱い、浮動小数点数は用いない。式には単位（円/年、円/月）を付し、単位の異なる値の加減と比較は型検査で拒否する。規則の例外関係は優先の宣言で明示し、配列の順序からは推定しない。国民年金法の部分は独立したモデルとし、公開された出力のみを児童扶養手当法のモデルから参照する。仮定は{n_assumptions}件明示し、専門家の確認を受けた根拠は{n_expert}件である。</p>

<h3>2.2 判定の手順</h3>
<figure>
  <figcaption class="head">入力 x、出力 y、入力領域 D、入出力の関係 R、前提 A、性質 P に対する判定</figcaption>
  <div class="flow">
    <div class="q"><span class="step">1</span>D(x) ∧ A(x) は充足可能か</div>
    <ul class="a"><li><b>不能</b> 前提を満たす入力がない。成立とは扱わない</li><li><b>可能</b> 2へ</li></ul>
    <div class="q"><span class="step">2</span>D(x) ∧ A(x) ∧ R(x, y) ∧ ¬P(x, y) は充足可能か</div>
    <ul class="a"><li><b>不能</b> 性質が成り立つ</li><li><b>可能</b> 反例が得られる。解を具体評価器で再計算する</li><li><b>判定不能</b> 成功とは扱わない</li></ul>
  </div>
  <figcaption>存在を問う仮説は ¬P の代わりに P の充足可能性を判定する。改正前後の比較では二つのモデルの同名の入力を同一の変数とし、単調性の検証では同一モデルの写しを二つ用いる。</figcaption>
</figure>

<h2>3. 検証で得られた事例</h2>
<h3>3.1 所得の算定方法の変更による改正効果の相殺</h3>
<figure>
  <figcaption class="head">同一の受給資格者を三つのモデルで計算した手当月額</figcaption>
  {fig_offset}
</figure>
<p>改正は併給調整の緩和と所得への非課税年金の算入から成る。両者を分けるため、併給調整のみを改正後の規定とした反実仮想のモデルを加えて比較した。併給調整のみが改正されていれば {mid_amount}円が支給される者が、改正後は非課税年金に係る所得 {misc}円の算入により、改正前と同じく0円となる事例が得られた。</p>
<figure>
  {curve}
  <figcaption>上の事例の受給資格者について、所得の額と所得による停止後の額の関係を改正後の規定で計算した。手当月額は曲線と横線の差であり、曲線が横線以下であれば0円となる。所得の額は算入しない場合 {mid_income}円、算入する場合 {new_income}円で、停止後の額は {new_after}円に下がる。</figcaption>
  <details><summary>数値の表</summary><table id="curve-table"><thead><tr><th>所得の額（円／年）</th><th>所得による停止後の額（円／月）</th></tr></thead><tbody>{curve_table}</tbody></table></details>
</figure>
<p>これは規定の誤りではない。二つの変更がそれぞれの規定どおりに作用した結果であり、条文を別々に読む限り現れにくい組み合わせの事例である。</p>

<h3>3.2 改正前に適用される入力のない規則</h3>
<figure>
  {fig_level}
</figure>
<p>改正前の施行令第6条の4は、公的年金給付の額が手当額未満であれば、手当のうち年金額に相当する部分のみを支給停止とする。障害基礎年金の月額相当は子の加算がなくても {min_pension}円で手当額を上回るため、この規定が適用される入力は存在しない。全規則を対象に適用される入力の有無を検証したところ、該当する規則はこの一つのみであった。こども家庭庁のQ&amp;Aの「これまでは…児童扶養手当は支給されませんでした」という説明と一致する。</p>

<h3>3.3 監護等児童の数と手当額</h3>
<figure>
  <figcaption class="head">1 の例と同じ母が、監護等児童の全員について子の加算を受ける場合（改正後）</figcaption>
  {fig_kids}
</figure>
<p>手当額は児童数に応じて加算されるが、差し引く額は {kid_reductions}円であり、3人の場合が最も小さい。3人目の子の加算の月額相当は {third_addition}円で1人目・2人目より低く、施行令第6条の6が2人目以降の児童について比較する額に上限を設けているためである。</p>
<figure>
  <figcaption class="head">第13条の2第4項の検証（2人以上の場合の手当額は1人の場合を下回らない）</figcaption>
  <table><thead><tr><th>検証仮説</th><th>改正前</th><th>改正後</th></tr></thead><tbody>{multi_rows}</tbody></table>
</figure>
<figure>
  <figcaption class="head">差が100円未満となる事例（改正後、扶養親族等の数は同じ）</figcaption>
  {fig_margin}
</figure>
<p>第4項は手当額が1人の場合を下回らないことのみを定め、差の大きさは定めない。所得による停止と年金による減額の合計が手当額に近い者では、1人の場合 {margin_b}円、2人の場合 {margin_a}円となる。改正前は年金の全額と比較するため、児童数によらず全額支給停止となる。</p>

<h2>4. 誤ったモデルを検出できるか</h2>
<p>仮説が条文の意味の誤りを見分けられなければ、「成り立つ」という結果は根拠にならない。これを確かめるため、誤らせたモデルに同じ仮説を適用し、いずれかの仮説の結果が変われば検出したとした。{mut_total}個のうち{mut_detected}個を検出した。例は結果が変わった仮説の一つである。</p>
<figure>
  <figcaption class="head">金額や条件を一か所ずつ誤らせたモデルと、検証仮説による検出の有無</figcaption>
  {fig_mut}
</figure>

<h2>5. 反例の扱い</h2>
<p>性質を満たさない事例が得られても、法令の欠陥としては数えない。開発中に得られた{n_findings}件の原因を個別に調べ、法令の性質に起因するものは{n_law}件であった。</p>
<table class="findings"><thead><tr><th>得られた事例</th><th>原因</th><th>対応</th></tr></thead><tbody>{findings_rows}</tbody></table>

<h2>6. 限界</h2>
<ul>
  <li>対象は、監護等児童が3人まで、受給資格者が父または母、本人の公的年金給付が障害基礎年金のみの場合に限る。支給対象月は2020年11月から2021年3月までである。</li>
  <li>「成立」はモデルと仮定の範囲での判定であり、法令が正しいことの証明ではない。</li>
  <li>得られた事例は条件を満たす一例であり、該当者の数は分からない。</li>
  <li>確定値として入力する値（課税所得など）の誤りは、この検証では検出できない。</li>
</ul>

<footer>
<p>モデル、検証結果、未解決事項は <a href="{repo}">GitHub のリポジトリ</a> にある（MIT License）。本ページはリポジトリのモデルと検証結果から自動生成した（commit {commit}）。法令本文の出典は e-Gov 法令検索である。</p>
</footer>
</main>
<div class="tip" id="tip" role="status" aria-live="polite"></div>
<script>{script}</script>
</body>
</html>
"""


CSS = """:root {
  color-scheme: light;
  --page: #f9f9f7; --surface: #fcfcfb; --ink: #0b0b0b; --ink-2: #52514e; --muted: #6f6d68;
  --grid: #e1e0d9; --axis: #c3c2b7; --border: rgba(11,11,11,0.10);
  --s1: #2a78d6; --s2: #eb6834; --s3: #b9b7ae; --bar: #6f6d68; --on-fill: #ffffff;
}
@media (prefers-color-scheme: dark) {
  :root:where(:not([data-theme="light"])) {
    color-scheme: dark;
    --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #9a9890;
    --grid: #2c2c2a; --axis: #383835; --border: rgba(255,255,255,0.10);
    --s1: #3987e5; --s2: #d95926; --s3: #55544f; --bar: #9a9890;
  }
}
:root[data-theme="dark"] {
  color-scheme: dark;
  --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #9a9890;
  --grid: #2c2c2a; --axis: #383835; --border: rgba(255,255,255,0.10);
  --s1: #3987e5; --s2: #d95926; --s3: #55544f; --bar: #9a9890;
}
* { box-sizing: border-box; }
body { margin: 0; background: var(--page); color: var(--ink);
  font: 17px/1.8 system-ui, -apple-system, "Segoe UI", "Hiragino Sans", "Noto Sans JP", sans-serif; }
main { max-width: 760px; margin: 0 auto; padding: 48px 16px 80px; }
h1 { font-size: 1.7rem; line-height: 1.4; margin: 0 0 12px; }
h2 { font-size: 1.25rem; margin: 64px 0 12px; padding-top: 16px; border-top: 1px solid var(--grid); }
h3 { font-size: 1.05rem; margin: 36px 0 6px; }
p { margin: 0 0 14px; }
.lead { color: var(--ink-2); }
.note { font-size: 0.9rem; color: var(--ink-2); }
.notice { font-size: 0.88rem; color: var(--ink-2); border-left: 3px solid var(--axis); padding: 4px 0 4px 12px; margin: 20px 0 0; }
figure { margin: 16px 0; background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 16px; }
figcaption { font-size: 0.88rem; color: var(--ink-2); margin-top: 10px; line-height: 1.7; }
figcaption.head { margin: 0 0 12px; color: var(--ink); font-weight: 600; }
.fig { width: 100%; height: auto; display: block; overflow: visible; }
.legend { display: flex; gap: 16px; flex-wrap: wrap; font-size: 0.85rem; color: var(--ink-2); margin-bottom: 10px; }
.sw { display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 6px; vertical-align: -1px; }
.sw.paid, .seg.paid { background: var(--s1); } .sw.pension, .seg.pension { background: var(--s2); }
.sw.income, .seg.income { background: var(--s3); } .seg.bar { background: var(--bar); }
.bars { display: flex; flex-direction: column; gap: 14px; }
.bar-head { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; font-size: 0.9rem; margin-bottom: 4px; }
.bar-head > span:first-child { min-width: 0; }
.bar-val { color: var(--ink-2); font-variant-numeric: tabular-nums; white-space: nowrap; }
.bar-val b { color: var(--ink); font-size: 1.05rem; }
.track { position: relative; display: flex; height: 30px; }
.detect { list-style: none; padding: 0; margin: 0; }
.detect li { margin: 0; padding: 10px 0; border-bottom: 1px solid var(--grid); }
.detect li:last-child { border-bottom: 0; }
.detect-head { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; font-size: 0.92rem; }
.detect-head .chip { flex: none; }
.detect-note { font-size: 0.8rem; color: var(--ink-2); margin-top: 2px; }
.chip.miss { border-style: dashed; color: var(--ink-2); }
.seg { display: flex; align-items: center; height: 100%; margin-right: 2px; border-radius: 4px; overflow: hidden; min-width: 2px; }
.seg em { font-style: normal; font-size: 0.8rem; font-weight: 600; padding: 0 8px; color: var(--on-fill); white-space: nowrap; font-variant-numeric: tabular-nums; }
.seg.income em { color: var(--ink); }
.levels .track { height: 18px; }
.rule { position: absolute; top: -6px; bottom: -6px; width: 0; border-left: 2px dashed var(--ink-2); }
.rule-label { font-size: 0.8rem; color: var(--ink-2); margin-top: -6px; }
.pipe { list-style: none; padding: 0; margin: 16px 0; display: grid; grid-template-columns: repeat(4, 1fr); gap: 20px; counter-reset: s; }
.pipe li { position: relative; background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 12px; display: flex; flex-direction: column; gap: 2px; margin: 0; }
.pipe li + li::before { content: "→"; position: absolute; left: -10px; top: 50%; transform: translate(-50%, -50%); color: var(--muted); font-size: 0.9rem; }
.pipe .k { font-size: 0.85rem; font-weight: 600; }
.pipe .v { font-size: 1.9rem; font-weight: 700; line-height: 1.2; font-variant-numeric: tabular-nums; }
.pipe .v small { font-size: 0.85rem; font-weight: 400; margin-left: 2px; }
.pipe .d { font-size: 0.8rem; color: var(--ink-2); line-height: 1.6; }
.flow { display: grid; grid-template-columns: 1fr 1fr; gap: 10px 16px; align-items: start; }
.flow .q { border: 1px solid var(--axis); border-radius: 10px; padding: 10px 12px; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 0.88rem; }
.flow .step { display: inline-block; width: 1.5em; height: 1.5em; line-height: 1.5em; text-align: center; border-radius: 50%; background: var(--ink); color: var(--page); font-size: 0.75rem; margin-right: 8px; font-family: system-ui, sans-serif; }
.flow .a { list-style: none; padding: 0; margin: 0; font-size: 0.88rem; }
.flow .a li { display: grid; grid-template-columns: 5.5em 1fr; margin: 0 0 6px; padding-left: 12px; border-left: 2px solid var(--grid); }
.grid { stroke: var(--grid); stroke-width: 1; }
.tick { fill: var(--muted); font-size: 12px; }
.line { fill: none; stroke: var(--s1); stroke-width: 2; stroke-linejoin: round; }
.sub { stroke: var(--s2); stroke-width: 2; stroke-dasharray: 6 4; }
.mark { fill: var(--ink); stroke: var(--surface); stroke-width: 2; }
.shift { fill: none; stroke: var(--ink-2); stroke-width: 1.5; stroke-dasharray: 4 3; }
.arrowhead { fill: var(--ink-2); }
.annot { fill: var(--ink); font-size: 12px; }
.cross { stroke: var(--axis); stroke-width: 1; }
.hit { fill: transparent; }
.curve.narrow { display: none; }
.tip { position: fixed; pointer-events: none; background: var(--surface); color: var(--ink); border: 1px solid var(--border);
  border-radius: 8px; padding: 6px 10px; font-size: 0.8rem; line-height: 1.5; box-shadow: 0 4px 16px rgba(0,0,0,0.12); opacity: 0; transition: opacity .12s; }
table { width: 100%; border-collapse: collapse; font-size: 0.9rem; }
th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--grid); vertical-align: top; }
th { color: var(--ink-2); font-weight: 600; }
td.nw { white-space: nowrap; }
.chip { display: inline-block; font-size: 0.8rem; border: 1px solid var(--axis); border-radius: 999px; padding: 0 8px; }
.chip.law { background: var(--ink); color: var(--page); border-color: var(--ink); }
details { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px; margin: 10px 0 0; }
summary { cursor: pointer; font-weight: 600; font-size: 0.9rem; }
details table { margin-top: 8px; }
details tbody { display: block; max-height: 320px; overflow-y: auto; }
details thead, details tbody tr { display: table; width: 100%; table-layout: fixed; }
ul { padding-left: 1.2em; margin: 0 0 14px; }
li { margin: 4px 0; }
a { color: var(--s1); }
footer { margin-top: 64px; font-size: 0.85rem; color: var(--muted); }
@media (max-width: 640px) {
  .pipe { grid-template-columns: 1fr 1fr; }
  .pipe li + li::before { display: none; }
  .flow { grid-template-columns: 1fr; }
  .flow .a { margin-bottom: 8px; }
}
@media (max-width: 520px) {
  td.nw { white-space: normal; }
  .findings thead { display: none; }
  .findings tr, .findings td { display: block; }
  .findings td { border: 0; padding: 2px 0; }
  .findings tr { border-bottom: 1px solid var(--grid); padding: 10px 0; }
  .findings td:first-child { font-weight: 600; }
  figure { padding: 12px; }
  .curve.wide { display: none; } .curve.narrow { display: block; }
}
@media (prefers-reduced-motion: reduce) { .tip { transition: none; } }
"""

SCRIPT = """(() => {
  const tip = document.getElementById("tip");
  const rows = [...document.querySelectorAll("#curve-table tbody tr")];
  const pts = rows.map(r => [...r.children].map(td => Number(td.textContent.replace(/,/g, ""))));
  const fmt = n => n.toLocaleString("ja-JP");
  const show = (html, e) => {
    tip.innerHTML = html; tip.style.left = (e.clientX + 14) + "px"; tip.style.top = (e.clientY - 10) + "px";
    tip.style.opacity = 1;
  };
  document.querySelectorAll("svg.curve").forEach(svg => {
    const xmax = +svg.dataset.xmax, ml = +svg.dataset.ml, pw = +svg.dataset.pw, sub = +svg.dataset.sub;
    const cross = svg.querySelector(".cross"), hit = svg.querySelector(".hit");
    hit.addEventListener("pointermove", e => {
      const box = svg.getBoundingClientRect();
      const sx = (e.clientX - box.left) * svg.viewBox.baseVal.width / box.width;
      const x = Math.max(0, Math.min(xmax, (sx - ml) / pw * xmax));
      let best = pts[0];
      for (const p of pts) if (Math.abs(p[0] - x) < Math.abs(best[0] - x)) best = p;
      const px = ml + pw * best[0] / xmax;
      cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", "visible");
      show(`所得の額 ${fmt(best[0])}円<br>所得による停止後の額 ${fmt(best[1])}円<br>手当月額 ${fmt(Math.max(0, best[1] - sub))}円`, e);
    });
    hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); tip.style.opacity = 0; });
  });
  document.querySelectorAll(".seg[title]").forEach(el => {
    const text = el.getAttribute("title");
    el.removeAttribute("title");
    el.addEventListener("pointermove", e => show(text, e));
    el.addEventListener("pointerleave", () => { tip.style.opacity = 0; });
  });
})();
"""


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "site"))
    args = ap.parse_args()
    path = build(Path(args.out))
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
