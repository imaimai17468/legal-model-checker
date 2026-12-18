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
    ("child-support-after-temporal.json", "経過措置と法令の版"),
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
    ("改正前のルールの一つが、どの家族にも適用されない", "法令の性質",
     "障害基礎年金は常に手当額を上回るため。公式Q&Aの説明と一致したので、そのまま結果とした"),
    ("存在しない月（2021年0月）を含む事例が出た", "モデルの誤り",
     "対象月が実在する年月であるという条件が抜けていた。条件を追加した"),
    ("経過措置の支給開始月についての仮説が成り立たない事例が出た", "仮説の書き方の不足",
     "条文は「要件該当日と受給権取得日のいずれか遅い日」の翌月。仮説に前提を書き足した"),
    ("効果が消える事例の所得額が、障害基礎年金だけでは大きすぎた", "入力の扱いの不足",
     "外部から受け取る所得額と年金額の整合を制約していなかった。上限を置いて同じ事例があることを確かめ、未解決事項に記録した"),
    ("片方のモデルにしかない入力の扱いを誤っていた", "エンジンの誤り",
     "比較のプログラムを修正した"),
    ("非課税年金を所得に数え忘れる誤りに、どの検証も気づかなかった", "検証の不足",
     "誤らせたモデルを使った試験で分かった。公式Q&Aを根拠に仮説を追加した"),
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
         "label": f"非課税年金を数えない: {yen(int(o_mid['monthly_amount']))}円", "anchor": "end",
         "dy": 22, "title": f"所得の額 {yen(int(o_mid['income_amount']))}円"},
        {"x": int(o_new["income_amount"]), "y": int(o_new["monthly_amount"]),
         "label": f"数える: {yen(int(o_new['monthly_amount']))}円", "anchor": "start", "dy": -10,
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
            cell = f"気づいた（{len(m['detected_by'])}件）。例: {esc(noticed)}"
        else:
            cell = "気づかなかった（この範囲では結果が変わらない誤り）"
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
<title>法律の形式検証を条文の意味まで試す</title>
<meta name="description" content="2021年の児童扶養手当の改正を題材に、条文の要件と金額の計算を形式モデルにして検証した。何を検証し、何が分かり、見つかったものをどう扱ったか。">
<style>{css}</style>
</head>
<body>
<main>
<h1>法律の形式検証を、条文の意味まで含めて試す</h1>
<p class="lead">法律を証明支援系やソルバーで検証すると、人が条文を読むだけでは気づきにくい何が分かるのか。2021年3月の児童扶養手当の改正を題材に試しました。</p>
<p class="lead">条文同士の参照が正しいかを調べるのではありません。受給の要件と手当額の計算を、事実を入れると結論と金額が出る形（形式モデル）に書き直しました。そのうえで、改正前と改正後のルールを、あらゆる事実の組み合わせについてソルバー（条件を満たす入力を探す道具。今回は Z3）で比べました。</p>
<p class="notice">研究のための検証で、個別の受給の可否や金額を判断するものではありません。法律の専門家のレビューはまだ受けていません。結果は、モデルに書いた範囲と仮定の中でのものです。</p>

<h2>1. 何を検証したか</h2>
<p>対象は、障害基礎年金を受けているひとり親の児童扶養手当です。改正前は年金全体と手当額を比べていましたが、改正後は年金のうち子の加算の部分だけを差し引くようになりました。同時に、手当の所得制限で数える所得に非課税の年金も含めるようになりました。</p>
<p>モデルに書いたのは次の4つです。どれも条文の要件と金額の計算そのもので、条番号と原文の引用を付けています。</p>
<ul>
  <li>受給の要件（児童扶養手当法 第3条・第4条）</li>
  <li>所得による支給制限と、一部支給の額の計算（第9条・第10条、施行令 第2条の4・第4条）</li>
  <li>障害基礎年金との調整（第13条の2、施行令 第6条の4・第6条の6・第6条の7、国民年金法 第33条・第33条の2）</li>
  <li>支給の開始月と、改正時の申請期限（第7条、令和2年法律第40号 附則第13条）</li>
</ul>
<figure>
  <div class="legend"><span><i style="background:var(--s1)"></i>支給される額</span><span><i style="background:var(--s2)"></i>年金のため支給しない額</span></div>
  {bar}
  <figcaption>例: 障害基礎年金2級（子の加算あり）を受けて子1人を育てる母の、2021年3月分の手当（架空の事例）。改正前は年金全体（月額にして {before_pension}円）が手当額 {allowance}円 を上回るため {before_amount}円。改正後は子の加算の部分（月額にして {after_pension}円）だけを差し引いて {after_amount}円。どちらも形式モデルが計算した値です。</figcaption>
</figure>

<h3>金額や条件を書き換えたら、検証は気づくか</h3>
<p>意味を検証しているかどうかは、ルールをわざと誤らせてみると分かります。誤らせたモデル {mut_total}個 を作り、事前に書いておいた検証仮説が気づくかを試しました。{mut_detected}個 で、少なくとも一つの仮説が成り立たなくなりました。</p>
<table><thead><tr><th>誤らせ方</th><th>検証が気づいたか</th></tr></thead><tbody>{mut_rows}</tbody></table>

<h2>2. 分かったこと</h2>
<h3>所得の数え方の変更で、改正の効果が消える人がいる</h3>
<p>改正は「年金との調整を緩める」変更と「所得に非課税年金を数える」変更の組み合わせでした。2つを分けて比べるため、年金との調整だけを改正した仮想のルール（実在しない）も作り、3つのルールを比べました。</p>
<p>すると、所得が手当の全部停止の限度額（{limit_stop}円）のすぐ下にある人では、非課税年金に係る所得 {misc}円 が加わって限度額に届き、手当が0円になる事例が見つかりました。年金との調整だけが改正されていれば {mid_amount}円 支給されたはずの人が、改正後も改正前と同じ {old_amount}円 です。</p>
<figure>
  {curve}
  <figcaption>年金による減額がない人の、所得の額と手当月額の関係（改正後のルール）。所得が増えると手当は少しずつ減り、限度額に届くと一度に0円になります。点は上の事例で、非課税年金を数えない場合（所得の額 {mid_income}円）と数える場合（{new_income}円）です。</figcaption>
  <details><summary>数値の表</summary><table><thead><tr><th>所得の額（円／年）</th><th>手当月額（円）</th></tr></thead><tbody>{curve_table}</tbody></table></details>
</figure>
<p>これは法令の誤りという意味ではありません。2つの変更がそれぞれの趣旨どおりに働いた結果として、限度額のすぐ下の人では効果が打ち消し合う、ということです。条文を別々に読んでいると気づきにくい組み合わせの例です。</p>

<h3>改正前は、あるルールがどの家族にも適用されなかった</h3>
<p>改正前の政令には、年金が手当より少ない場合に、年金の分だけ減らして残りを支給するルールがありました。しかし障害基礎年金は、子の加算がなくても月額 {min_pension}円 以上あり、常に手当額を上回ります。そのため、障害基礎年金だけを受ける人にこのルールが適用されることはなく、手当は必ず全額支給されませんでした。</p>
<p>すべてのルールについて「適用される事例が存在するか」を調べたところ、このルールだけが該当なしでした。公式Q&Aの「これまでは…児童扶養手当は支給されませんでした」という説明と一致します。</p>

<h2>3. 見つかったものをどう扱ったか</h2>
<p>検証で成り立たない事例が出たとき、それを「法律のバグ」とは数えません。原因が法令にあるのか、モデルや仮説の書き方にあるのか、検証のプログラムにあるのかを一つずつ調べました。作業中に出たものは次のとおりで、法令の性質によるものは1件でした。</p>
<table class="findings"><thead><tr><th>出たもの</th><th>原因</th><th>対応</th></tr></thead><tbody>{findings_rows}</tbody></table>
<p>結果が揺れないことも確かめています。ソルバーが見つけた事例 {reproduced}件 は、すべて別に作った計算プログラムでもう一度計算し、同じ値になりました（食い違い {mismatched}件）。検証 {total}件 の結果はファイルに保存してあり、誰でもネットワークなしで同じ結果を再現できます。結果のうち {met}件 は、事前に書いた期待どおりでした。</p>

<h2>4. 入力をどう確かめたか</h2>
<p>モデルに入れるものが誤っていれば、検証の結果も誤ります。そこで、入力を次のように確かめました。</p>
<ul>
  <li><strong>法令の版:</strong> e-Gov 法令検索から、2021年2月28日時点（改正前）と3月1日時点（改正後）の版を取得しました。{n_files}ファイルを、取得日時とハッシュ値で固定しています。現在の条文ではなく、当時の条文を使っています。</li>
  <li><strong>条文の引用:</strong> モデルの要件・金額には、条番号と原文の引用を付けました。引用した {q_total}か所 のうち {q_ok}か所 が、固定した原文に一字一句含まれることをプログラムで確かめています。</li>
  <li><strong>仮定:</strong> 条文だけでは決まらないこと（いつの時点の事実で判定するか、など）は、仮定として {n_assumptions}件 書き出しました。障害等級の認定や課税所得の計算のように、行政や税の判断に任せる値は、計算済みの値として受け取ります。検証の中で推定することはしていません。</li>
  <li><strong>専門家のレビュー:</strong> 専門家の確認を受けた根拠は {n_expert}件 です。条文の読み方には確認が必要な点が残っています（例: 子の加算の計算に使う率は政令に数値がなく、公式資料から推論した。公式の金額とは一致する）。</li>
</ul>

<h2>5. 限界</h2>
<ul>
  <li>対象は、子が1人、受け取る人が父または母、親の年金が障害基礎年金だけの場合です。対象月は2020年11月〜2021年3月です。</li>
  <li>「成り立つ」は、モデルとその仮定の範囲での結論です。法令が正しいことの証明ではありません。</li>
  <li>見つかった事例は一例です。現実にどれくらいいるかは分かりません。</li>
  <li>計算済みとして受け取る値（課税所得など）が誤っていても、この検証では分かりません。</li>
</ul>

<footer>
<p>検証のすべての結果、モデル、未解決事項は <a href="{repo}">GitHub のリポジトリ</a> にあります（MIT License）。このページはリポジトリのモデルと検証結果から自動生成しています（commit {commit}）。法令の本文の出典は e-Gov 法令検索です。</p>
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
