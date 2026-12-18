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
import subprocess
from pathlib import Path
from typing import Any

from lmc.evaluator.concrete import evaluate
from lmc.model.loader import Model, load_model

ROOT = Path(__file__).resolve().parents[1]
REPO_URL = "https://github.com/imaimai17468/legal-model-checker"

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
    ("child-support-amendment-controlled.json", "改正前と改正後の比較"),
    ("child-support-after-temporal.json", "経過措置と法令の時点"),
    ("child-support-after-structural.json", "改正後モデルの構造と金額"),
    ("child-support-before-structural.json", "改正前モデルの構造と金額"),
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

def split_bar_figure(rows: list[tuple[str, int, int, str]]) -> str:
    """Horizontal 100% bars of the full allowance: paid part vs part not paid."""
    total = rows[0][1] + rows[0][2]
    w, label_w, bar_h, gap = 640, 72, 28, 44
    plot_w = w - label_w - 8
    h = len(rows) * gap + 8
    parts = [f'<svg class="fig" viewBox="0 0 {w} {h}" role="img" '
             f'aria-label="手当額 {yen(total)}円 の内訳（改正前と改正後）">']
    for i, (label, paid, stopped, note) in enumerate(rows):
        y = 8 + i * gap
        parts.append(f'<text class="axis-label" x="0" y="{y + bar_h / 2 + 5}">{esc(label)}</text>')
        x0 = label_w
        segs = [("paid", paid, "支給される額"), ("stopped", stopped, "年金のため支給しない額")]
        x = x0
        for cls, val, name in segs:
            if val <= 0:
                continue
            seg_w = plot_w * val / total
            inner = max(seg_w - 2, 1)  # 2px surface gap between fills
            parts.append(
                f'<rect class="seg {cls}" x="{x:.1f}" y="{y}" width="{inner:.1f}" '
                f'height="{bar_h}" rx="4"><title>{esc(label)}: {name} {yen(val)}円</title></rect>')
            if seg_w > 90:
                parts.append(f'<text class="seg-label" x="{x + 10:.1f}" y="{y + bar_h / 2 + 5}">'
                             f'{yen(val)}円</text>')
            x += seg_w
        del note
    parts.append("</svg>")
    return "".join(parts)


def income_curve(model: Model, base: dict[str, Any], marks: list[dict[str, Any]],
                 x_max: int) -> tuple[str, list[tuple[int, int]]]:
    """Two renderings of the same curve: wide (desktop) and narrow (phone)."""
    pts = curve_points(model, base, x_max)
    wide = curve_svg(pts, marks, x_max, "wide", 640, 300, 64, 80, 500000)
    narrow = curve_svg(pts, marks, x_max, "narrow", 360, 320, 44, 64, 1000000)
    return wide + narrow, pts


def curve_points(model: Model, base: dict[str, Any], x_max: int) -> list[tuple[int, int]]:
    pts: list[tuple[int, int]] = []
    flat = int(model.constants["flat_deduction"].value)
    xs = sorted({*range(0, x_max + 1, 10000), 489999, 490000, 1919999, 1920000})
    for x in xs:
        v = run(model, {**base, "claimant_total_income_2019": x + flat})
        pts.append((x, int(v["monthly_amount"])))
    return pts


def curve_svg(pts: list[tuple[int, int]], marks: list[dict[str, Any]], x_max: int, variant: str,
              w: int, h: int, ml: int, mr: int, x_step: int) -> str:
    """Monthly allowance as a function of the statutory income amount (no pension)."""
    mt, mb = 24, 52
    pw, ph = w - ml - mr, h - mt - mb
    y_max = 45000

    def sx(x: float) -> float:
        return ml + pw * x / x_max

    def sy(y: float) -> float:
        return mt + ph * (1 - y / y_max)

    out = [f'<svg class="fig curve {variant}" viewBox="0 0 {w} {h}" role="img" '
           f'aria-label="所得の額と手当月額の関係" data-xmax="{x_max}" data-ymax="{y_max}" '
           f'data-ml="{ml}" data-mt="{mt}" data-pw="{pw}" data-ph="{ph}">']
    for yv in (0, 10000, 20000, 30000, 40000):
        out.append(f'<line class="grid" x1="{ml}" x2="{w - mr}" y1="{sy(yv):.1f}" y2="{sy(yv):.1f}"/>')
        out.append(f'<text class="tick" x="{ml - 8}" y="{sy(yv) + 4:.1f}" text-anchor="end">'
                   f'{yv // 10000 if yv else 0}{"万" if yv else ""}</text>')
    for xv in range(0, x_max + 1, x_step):
        out.append(f'<text class="tick" x="{sx(xv):.1f}" y="{h - mb + 18}" text-anchor="middle">'
                   f'{xv // 10000}万</text>')
    out.append(f'<text class="tick" x="{ml + pw}" y="{h - 6}" text-anchor="end">所得の額（円／年）</text>')
    out.append(f'<text class="tick" x="0" y="{mt - 10}">手当月額（円）</text>')
    # Draw a vertical drop where the amount jumps, instead of a sloped segment.
    d = []
    prev: tuple[int, int] | None = None
    for x, y in pts:
        if prev is None:
            d.append(f"M{sx(x):.1f},{sy(y):.1f}")
        else:
            if prev[1] - y > 1000 and x - prev[0] <= 1:
                d.append(f"L{sx(prev[0]):.1f},{sy(y):.1f}")
            d.append(f"L{sx(x):.1f},{sy(y):.1f}")
        prev = (x, y)
    out.append(f'<path class="line" d="{" ".join(d)}"/>')
    if len(marks) == 2:
        a, b = marks
        out.append(f'<defs><marker id="arrowhead-{variant}" viewBox="0 0 10 10" refX="9" refY="5" '
                   'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
                   '<path d="M0,0 L10,5 L0,10 z" class="arrowhead"/></marker></defs>')
        out.append(f'<path class="shift" d="M{sx(a["x"]) + 7:.1f},{sy(a["y"]) + 4:.1f} '
                   f'L{sx(b["x"]) - 8:.1f},{sy(b["y"]) - 5:.1f}" marker-end="url(#arrowhead-{variant})"/>')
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

    bar = split_bar_figure([
        ("改正前", int(vb["monthly_amount"]), allowance - int(vb["monthly_amount"]), ""),
        ("改正後", int(va["monthly_amount"]), allowance - int(va["monthly_amount"]), ""),
    ])

    controlled = "child-support-amendment-controlled.json"
    offset = result(controlled, "amendment.offset-full-bounded")
    reach = result("child-support-before-structural.json", "struct.reachability")
    oi = offset["case"]["instances"]
    o_old, o_mid, o_new = (oi[k]["outputs"] for k in ("old", "mid", "new"))
    misc = int(oi["new"]["inputs"]["nontaxable_pension_misc_income_2019"])
    min_pension = run(before, {**case, "child_maintained_by_claimant": False})
    curve_base = {**case, "dbp_receivable": False, "nontaxable_pension_misc_income_2019": 0,
                  "n_dependents": 0, "n_elderly_dependents": 0, "n_specific_dependents": 0,
                  "child_maintained_by_claimant": False}
    limit_stop = int(after.constants["limit_stop_base"].value)
    x_max = max(2500000, (int(o_new["income_amount"]) // 500000 + 1) * 500000)
    curve, pts = income_curve(after, curve_base, [
        {"x": int(o_mid["income_amount"]), "y": int(o_mid["monthly_amount"]),
         "label": f"非課税年金を算入しない: {yen(int(o_mid['monthly_amount']))}円", "anchor": "end",
         "dy": 22, "title": f"所得の額 {yen(int(o_mid['income_amount']))}円"},
        {"x": int(o_new["income_amount"]), "y": int(o_new["monthly_amount"]),
         "label": f"算入する: {yen(int(o_new['monthly_amount']))}円", "anchor": "start", "dy": -10,
         "title": f"所得の額 {yen(int(o_new['income_amount']))}円"},
    ], x_max)
    curve_table = "".join(f"<tr><td>{yen(x)}</td><td>{yen(y)}</td></tr>"
                          for x, y in pts if x % 100000 == 0 or x in (489999, 490000, 1919999, 1920000))

    # Mutation analysis: deliberately wrong models and whether a hypothesis noticed.
    mutation = json.loads((ROOT / "reports/mutation/summary.json").read_text("utf-8"))
    hyp = {}
    for fname in ("child-support-after-structural.json", "child-support-after-temporal.json",
                  controlled):
        for r in golden(fname):
            hyp[r["check_id"]] = r.get("hypothesis", r["check_id"])
    mut_rows = []
    for m in mutation["mutants"].values():
        if m["detected"]:
            # Show the hypothesis closest to the statute's content rather than a structural one.
            order = ("amendment.official", "amendment.income", "amendment.new", "temporal.",
                     "payment.", "amendment.", "monotonic.", "struct.")
            ids = [k.split(":", 1)[1] for k in m["detected_by"]]
            first = min(ids, key=lambda c: next((i for i, p in enumerate(order)
                                                  if c.startswith(p)), len(order)))
            noticed = hyp.get(first, first)
            cell = f"検出した（{len(m['detected_by'])}件）。例: {esc(noticed)}"
        else:
            cell = "検出しなかった（この範囲では結果が変わらない誤りである）"
        mut_rows.append(f"<tr><td>{esc(m['description'])}</td><td>{cell}</td></tr>")
    mut_total = len(mutation["mutants"])
    mut_detected = sum(1 for m in mutation["mutants"].values() if m["detected"])

    # Reproducibility over all child-support results.
    total = met = reproduced = mismatched = 0
    for fname, _ in SUITES:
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

    findings_rows = "".join(f'<tr><td>{esc(a)}</td><td class="nw"><span class="lbl">原因: </span>{esc(b)}</td><td>{esc(c)}</td></tr>'
                            for a, b, c in FINDINGS)
    unreachable = "、".join(before.rules[r].description for r in reach.get("unreachable_rules", []))
    del unreachable  # the rule is explained in plain words on the page instead

    try:
        commit = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT,
                                capture_output=True, text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        commit = "unknown"

    page = TEMPLATE.format(
        css=CSS,
        allowance=yen(allowance),
        before_amount=yen(int(vb["monthly_amount"])),
        after_amount=yen(int(va["monthly_amount"])),
        before_pension=yen(int(vb["pension_compared_monthly"])),
        after_pension=yen(int(va["pension_compared_monthly"])),
        bar=bar,
        min_pension=yen(int(min_pension["pension_compared_monthly"])),
        misc=yen(misc),
        mid_income=yen(int(o_mid["income_amount"])),
        new_income=yen(int(o_new["income_amount"])),
        mid_amount=yen(int(o_mid["monthly_amount"])),
        old_amount=yen(int(o_old["monthly_amount"])),
        limit_stop=yen(limit_stop),
        curve=curve, curve_table=curve_table,
        mut_rows="".join(mut_rows), mut_total=mut_total, mut_detected=mut_detected,
        findings_rows=findings_rows,
        total=total, met=met, reproduced=reproduced, mismatched=mismatched,
        min_partial=yen(dict(pts)[limit_stop - 1]),
        n_law=sum(1 for f in FINDINGS if f[1] == "法令の性質"),
        q_ok=q_ok, q_total=q_total, n_files=n_files, n_assumptions=len(assumptions),
        n_expert=n_expert,
        repo=REPO_URL, commit=esc(commit), script=SCRIPT,
    )
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "index.html"
    path.write_text(page, encoding="utf-8")
    (out_dir / ".nojekyll").write_text("", encoding="utf-8")
    return path


TEMPLATE = """<!doctype html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>法令の形式検証を条文の意味まで含めて試す</title>
<meta name="description" content="2021年3月施行の児童扶養手当法の改正を題材に、受給要件と手当額の算定を形式モデルとして記述し、SMT ソルバーで検証した結果。">
<style>{css}</style>
</head>
<body>
<main>
<h1>法令の形式検証を条文の意味まで含めて試す</h1>
<p class="lead">本稿は法令を形式モデルに変換し、SMT ソルバーで性質を検証したときに、条文を人が読むだけでは見落としやすい事項が検出できるかを検討するものである。題材は2021年3月施行の児童扶養手当法の改正（障害基礎年金との併給調整の見直し）である。</p>
<p class="lead">検証の対象は条文間の参照の整合ではない。参照先の欠落は参照関係のグラフを作れば検出でき、証明支援系やソルバーを要しない。本稿では受給要件、手当額の算定、併給調整、支給開始月を、事実を入力すると法的効果と金額が定まる形式モデルとして記述した。そのうえで、改正前と改正後のモデルを同一の入力変数で合成し、入力領域全体について性質を SMT ソルバー Z3 で検証した。</p>
<p class="notice">本稿は研究目的の検証であり、個別の受給資格や金額を判断するものではない。法制実務の専門家によるレビューは受けていない。結果はモデルに記述した範囲と明示した仮定の下でのみ成り立つ。</p>

<h2>1. 検証の対象と方法</h2>
<h3>1.1 対象とした規定</h3>
<p>対象は障害基礎年金を受給する父または母に支給される児童扶養手当である。改正前は障害基礎年金の全額（子の加算を含む）を手当額と比較していたが、改正後は子の加算に相当する額のみを手当額から差し引く。同時に、所得制限の判定に用いる所得に非課税の公的年金給付等を算入する規定が加わった。</p>
<p>形式モデルに記述したのは次の規定である。各規則、定数、派生値には条番号と原文の引用を付した。</p>
<ul>
  <li>受給要件（児童扶養手当法第3条、第4条）</li>
  <li>所得による支給制限と一部支給停止額の算定（同法第9条、第10条、施行令第2条の4、第4条）</li>
  <li>公的年金給付との併給調整（同法第13条の2、施行令第6条の4、第6条の6、第6条の7、国民年金法第17条、第33条、第33条の2）</li>
  <li>支給開始月と経過措置（同法第7条、令和2年法律第40号附則第13条）</li>
</ul>
<p>国民年金法の部分は独立したモデルとし、児童扶養手当法のモデルから参照する構成とした。参照する側は、参照される側が公開する出力（年金額、子の加算額など）のみを利用できる。参照される側の入力範囲と領域制約は、参照する側が満たすべき条件として別に検証する。</p>
<figure>
  <div class="legend"><span><i style="background:var(--s1)"></i>支給される額</span><span><i style="background:var(--s2)"></i>年金のため支給しない額</span></div>
  {bar}
</figure>
<p>例として、障害基礎年金2級（子の加算あり）を受給し、子1人を監護する母の2021年3月分の手当を示す（架空の事例）。改正前は年金額の月額換算 {before_pension}円が手当額 {allowance}円以上であるため、手当は全額支給停止となり{before_amount}円である。改正後は子の加算の月額換算 {after_pension}円のみを差し引き、{after_amount}円となる。いずれも形式モデルによる計算値である。</p>

<h3>1.2 モデルの表現</h3>
<p>モデルは型付きの式の抽象構文木（JSON）で記述する。型は真理値、整数、列挙型、有理数で、金額は整数、率は有理数として扱い、浮動小数点数は用いない。式には単位（円/年、円/月など）を付し、単位の異なる値の加減と比較は型検査で拒否する。年額から月額への換算は理由を記した変換としてのみ記述できる。端数処理は施行令の「五円未満の端数は切り捨て、五円以上十円未満の端数は十円に切り上げる」を、刻み幅と丸めの方式を指定した演算として記述した。</p>
<p>法的効果は判定の層ごとに規則の集合として記述する。各規則は適用条件と効果を持ち、例外関係は「この規則があの規則に優先する」という宣言で明示する。配列の順序から優先関係を推定することはしない。どの規則も有効にならない入力と、両立しない効果を与える規則が同時に有効になる入力は、それぞれ網羅性と排他性の違反として検出する。</p>

<h3>1.3 検証の定式化</h3>
<p>入力を x、出力を y、入力領域を D(x)、モデルが定める入出力の関係を R(x, y)、検証の前提を A(x)、性質を P(x, y) とする。全称的な性質は D(x) ∧ A(x) ∧ R(x, y) ∧ ¬P(x, y) が充足不能であることで成立とし、充足可能であれば反例を得る。存在的な問い（ある条件を満たす事例があるか）は、D(x) ∧ A(x) ∧ R(x, y) ∧ P(x, y) の充足可能性として判定する。いずれの場合も先に D(x) ∧ A(x) の充足可能性を確かめ、充足不能であれば空虚な成立として成功扱いしない。ソルバーが判定不能を返した場合も成功扱いしない。</p>
<p>改正前後の比較では二つのモデルの同名の入力を同一のソルバー変数として合成し、出力の差に関する性質を検証する。単調性の検証では同一モデルの写しを二つ用い、変化させる入力以外の入力を等しいとする制約を加える。</p>

<h3>1.4 誤ったモデルを検出できるか</h3>
<p>検証が条文の意味を対象にしているかは、規則を意図的に誤らせたモデルで確かめられる。金額や条件を一か所ずつ書き換えたモデルを{mut_total}個作り、あらかじめ記述した検証仮説の結果が変わるかを調べた。{mut_detected}個で少なくとも一つの仮説の結果が変わった。</p>
<table><thead><tr><th>誤らせ方</th><th>検出の有無</th></tr></thead><tbody>{mut_rows}</tbody></table>

<h2>2. 検証で得られた事例</h2>
<h3>2.1 所得の算定方法の変更による改正効果の相殺</h3>
<p>この改正は併給調整の緩和と、所得への非課税年金の算入という二つの変更から成る。両者の効果を分けるため、併給調整のみを改正後の規定とし、所得の算定は改正前のままとした反実仮想のモデル（実在しない規定）を作り、改正前、反実仮想、改正後の三つのモデルを同一の入力で比較した。</p>
<p>その結果、所得の額が全部支給停止の所得限度額 {limit_stop}円の直下にある者について、非課税年金に係る所得 {misc}円の算入により所得の額が限度額以上となり、手当が0円となる事例が得られた。この者は、併給調整のみが改正されていれば {mid_amount}円が支給され、改正後は改正前と同じく{old_amount}円である。</p>
<figure>
  {curve}
  <details><summary>数値の表</summary><table><thead><tr><th>所得の額（円／年）</th><th>手当月額（円）</th></tr></thead><tbody>{curve_table}</tbody></table></details>
</figure>
<p>上図は、年金による減額がない者について、所得の額と手当月額の関係を改正後の規定で計算したものである。所得の額が全部支給の限度額を超えると一部支給停止額が所得の額に応じて増え、全部支給停止の限度額に達すると手当月額は {min_partial}円から0円に変わる。図中の点は上記の事例で、非課税年金を算入しない場合の所得の額は {mid_income}円、算入した場合は {new_income}円である。</p>
<p>これは規定の誤りを示すものではない。二つの変更がそれぞれの規定どおりに作用した結果、限度額の直下にある者では改正の効果が打ち消される。個々の条文を別々に読む限り現れにくい、規定の組み合わせによる事例である。</p>

<h3>2.2 改正前に適用される事例のない規則</h3>
<p>改正前の施行令第6条の4には、公的年金給付の額が手当額未満であれば、手当のうち年金額に相当する部分のみを支給停止とする規定があった。しかし障害基礎年金の額は、子の加算がない場合でも月額換算で {min_pension}円以上であり、常に手当額を上回る。したがって、本人の公的年金給付が障害基礎年金のみである者には、この規定が適用される入力が存在せず、手当は常に全額支給停止となる。</p>
<p>全規則について有効となる入力が存在するかを検証したところ、該当する入力が存在しない規則はこの一つのみであった。この結果はこども家庭庁のQ&amp;Aにある「これまでは…児童扶養手当は支給されませんでした」という説明と一致する。</p>

<h2>3. 反例の扱い</h2>
<p>性質を満たさない事例が得られても、それを法令の欠陥として数えることはしない。原因が法令の性質、モデルの誤り、仮説の記述、検証プログラムのいずれにあるかを個別に調べた。開発中に得られた事例は次のとおりであり、法令の性質に起因するものは{n_law}件であった。</p>
<table class="findings"><thead><tr><th>得られた事例</th><th>原因</th><th>対応</th></tr></thead><tbody>{findings_rows}</tbody></table>
<p>結果の再現性も確認した。ソルバーが返した解（入力と出力の値の組）{reproduced}件は、SMT への変換とは独立に実装した具体評価器ですべて再計算し、全派生値が一致した（不一致{mismatched}件）。検証{total}件の結果は保存してあり、ネットワークに接続せずに再実行できる。{met}件すべてが事前に記述した期待結果と一致した。具体評価器と SMT 変換の一致は乱数で生成した入力と式による差分テストでも確認している。</p>

<h2>4. 入力の確認</h2>
<p>モデルへの入力が誤っていれば、検証結果も誤る。入力は次のように確認した。</p>
<ul>
  <li>法令の時点: e-Gov 法令API から、2021年2月28日時点（改正前）と同年3月1日時点（改正後）に施行されていた法令を取得した。{n_files}ファイルを取得日時と SHA-256 で固定し、改正当時に施行されていた条文を用いた。附則の「なお従前の例による」により令和元年の所得に適用される改正前の施行令第4条も、2020年9月1日時点の条文として別に固定した。</li>
  <li>条文の引用: モデルが引用した原文は {q_total}か所であり、{q_ok}か所すべてが固定した XML の本文に含まれることを機械的に照合した。</li>
  <li>仮定: 条文から一意に定まらない事項（判定に用いる事実の基準日など）を、仮定として{n_assumptions}件明示した。障害等級の認定、課税所得の算定など行政や税法上の判断に属する値は、確定した値として入力し、モデルの中で推定しない。</li>
  <li>専門家のレビュー: 専門家の確認を受けた根拠は{n_expert}件である。解釈に確認を要する点が残る。たとえば子の加算の算定に用いる改定率は政令に数値の記載がなく、公式資料から推定した。推定した率による計算額は公式の金額と一致する。</li>
</ul>

<h2>5. 限界</h2>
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


CSS = ':root {\n  color-scheme: light;\n  --page: #f9f9f7; --surface: #fcfcfb; --ink: #0b0b0b; --ink-2: #52514e; --muted: #6f6d68;\n  --grid: #e1e0d9; --axis: #c3c2b7; --border: rgba(11,11,11,0.10);\n  --s1: #2a78d6; --s2: #eb6834; --on-fill: #ffffff;\n}\n@media (prefers-color-scheme: dark) {\n  :root:where(:not([data-theme="light"])) {\n    color-scheme: dark;\n    --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #9a9890;\n    --grid: #2c2c2a; --axis: #383835; --border: rgba(255,255,255,0.10);\n    --s1: #3987e5; --s2: #d95926;\n  }\n}\n:root[data-theme="dark"] {\n  color-scheme: dark;\n  --page: #0d0d0d; --surface: #1a1a19; --ink: #f0efec; --ink-2: #c3c2b7; --muted: #9a9890;\n  --grid: #2c2c2a; --axis: #383835; --border: rgba(255,255,255,0.10);\n  --s1: #3987e5; --s2: #d95926;\n}\n* { box-sizing: border-box; }\nbody { margin: 0; background: var(--page); color: var(--ink);\n  font: 17px/1.8 system-ui, -apple-system, "Segoe UI", "Hiragino Sans", "Noto Sans JP", sans-serif; }\nmain { max-width: 720px; margin: 0 auto; padding: 48px 16px 80px; }\nh1 { font-size: 1.7rem; line-height: 1.4; margin: 0 0 12px; }\nh2 { font-size: 1.25rem; margin: 64px 0 12px; padding-top: 16px; border-top: 1px solid var(--grid); }\nh3 { font-size: 1.05rem; margin: 36px 0 6px; }\np { margin: 0 0 14px; }\n.lead { color: var(--ink-2); }\n.notice { font-size: 0.88rem; color: var(--ink-2); border-left: 3px solid var(--axis); padding: 4px 0 4px 12px; margin: 20px 0 0; }\n.hero { background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 24px; margin: 32px 0 0; }\n.hero .who { font-size: 0.9rem; color: var(--ink-2); margin-bottom: 16px; }\n.hero .nums { display: flex; align-items: center; gap: 20px; flex-wrap: wrap; }\n.hero .num { display: flex; flex-direction: column; }\n.hero .k { font-size: 0.85rem; color: var(--ink-2); }\n.hero .v { font-size: 2.4rem; font-weight: 700; line-height: 1.2; font-variant-numeric: tabular-nums; }\n.hero .v small { font-size: 1rem; font-weight: 400; margin-left: 2px; }\n.hero .arrow { font-size: 1.6rem; color: var(--muted); }\nfigure { margin: 20px 0; background: var(--surface); border: 1px solid var(--border); border-radius: 12px; padding: 16px; }\nfigcaption { font-size: 0.88rem; color: var(--ink-2); margin-top: 8px; }\n.fig { width: 100%; height: auto; display: block; overflow: visible; }\n.legend { display: flex; gap: 16px; flex-wrap: wrap; font-size: 0.85rem; color: var(--ink-2); margin-bottom: 8px; }\n.legend i { display: inline-block; width: 12px; height: 12px; border-radius: 3px; margin-right: 6px; vertical-align: -1px; }\n.seg.paid { fill: var(--s1); } .seg.stopped { fill: var(--s2); }\n.seg-label { fill: var(--on-fill); font-size: 13px; font-weight: 600; }\n.axis-label { fill: var(--ink); font-size: 14px; }\n.grid { stroke: var(--grid); stroke-width: 1; }\n.tick { fill: var(--muted); font-size: 12px; }\n.line { fill: none; stroke: var(--s1); stroke-width: 2; stroke-linejoin: round; }\n.mark { fill: var(--ink); stroke: var(--surface); stroke-width: 2; }\n.shift { fill: none; stroke: var(--ink-2); stroke-width: 1.5; stroke-dasharray: 4 3; }\n.arrowhead { fill: var(--ink-2); }\n.annot { fill: var(--ink); font-size: 12px; }\n.cross { stroke: var(--axis); stroke-width: 1; }\n.hit { fill: transparent; }\n.curve.narrow { display: none; }\n.tip { position: fixed; pointer-events: none; background: var(--surface); color: var(--ink); border: 1px solid var(--border);\n  border-radius: 8px; padding: 6px 10px; font-size: 0.8rem; line-height: 1.5; box-shadow: 0 4px 16px rgba(0,0,0,0.12); opacity: 0; transition: opacity .12s; }\n.finding { margin-top: 8px; }\n.how { font-size: 0.85rem; color: var(--muted); }\ntable { width: 100%; border-collapse: collapse; font-size: 0.9rem; }\nth, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--grid); vertical-align: top; }\nth { color: var(--ink-2); font-weight: 600; }\ntd.st, td.nw { white-space: nowrap; }\n.lbl { display: none; }\n.cid { font-size: 0.75rem; color: var(--muted); font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }\ndetails { background: var(--surface); border: 1px solid var(--border); border-radius: 10px; padding: 10px 14px; margin: 10px 0; }\nsummary { cursor: pointer; font-weight: 600; }\ndetails table { margin-top: 8px; }\nul { padding-left: 1.2em; margin: 0 0 14px; }\nli { margin: 4px 0; }\na { color: var(--s1); }\nfooter { margin-top: 64px; font-size: 0.85rem; color: var(--muted); }\n@media (max-width: 520px) {\n  td.st, td.nw { white-space: normal; }\n  .findings thead { display: none; }\n  .findings tr, .findings td { display: block; }\n  .findings td { border: 0; padding: 2px 0; }\n  .findings tr { border-bottom: 1px solid var(--grid); padding: 10px 0; }\n  .findings td:first-child { font-weight: 600; }\n  .findings .lbl { display: inline; color: var(--ink-2); } .hero .v { font-size: 2rem; }\n  figure { padding: 12px; }\n  /* SVG text is in viewBox units; the figures shrink to about half on phones. */\n  .seg-label { font-size: 22px; } .axis-label { font-size: 22px; }\n  .curve.wide { display: none; } .curve.narrow { display: block; }\n}\n@media (prefers-reduced-motion: reduce) { .tip { transition: none; } }\n'

SCRIPT = '(() => {\n  const tip = document.getElementById("tip");\n  const rows = [...document.querySelectorAll("figure details tbody tr")];\n  const pts = rows.map(r => [...r.children].map(td => Number(td.textContent.replace(/,/g, ""))));\n  const fmt = n => n.toLocaleString("ja-JP");\n  document.querySelectorAll("svg.curve").forEach(svg => {\n  const xmax = +svg.dataset.xmax, ml = +svg.dataset.ml, pw = +svg.dataset.pw;\n  const cross = svg.querySelector(".cross"), hit = svg.querySelector(".hit");\n  hit.addEventListener("pointermove", e => {\n    const box = svg.getBoundingClientRect();\n    const scale = svg.viewBox.baseVal.width / box.width;\n    const sx = (e.clientX - box.left) * scale;\n    const x = Math.max(0, Math.min(xmax, (sx - ml) / pw * xmax));\n    let best = pts[0];\n    for (const p of pts) if (Math.abs(p[0] - x) < Math.abs(best[0] - x)) best = p;\n    const px = ml + pw * best[0] / xmax;\n    cross.setAttribute("x1", px); cross.setAttribute("x2", px); cross.setAttribute("visibility", "visible");\n    tip.innerHTML = `所得の額 ${fmt(best[0])}円<br>手当月額 ${fmt(best[1])}円`;\n    tip.style.left = (e.clientX + 14) + "px"; tip.style.top = (e.clientY - 10) + "px"; tip.style.opacity = 1;\n  });\n  hit.addEventListener("pointerleave", () => { cross.setAttribute("visibility", "hidden"); tip.style.opacity = 0; });\n  });\n})();\n'


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "site"))
    args = ap.parse_args()
    path = build(Path(args.out))
    print(f"wrote {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
