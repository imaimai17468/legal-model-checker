"""Human readable rendering of results.  Wording avoids legal conclusions on purpose."""

from __future__ import annotations

from typing import Any

STATUS_TEXT = {
    "PROPERTY_HOLDS": "指定したモデル・入力領域・仮定の範囲では性質が成立（法令自体の証明ではない）",
    "COUNTEREXAMPLE": "指定した仮定で、性質を満たさない事例が得られた",
    "WITNESS": "指定した仮定で、条件を満たす事例が得られた",
    "NO_WITNESS": "指定したモデル・入力領域・仮定の範囲では該当事例なし",
    "VACUOUS": "入力領域と前提が空（空虚な成立のため成功扱いしない）",
    "INCONCLUSIVE": "判定不能（タイムアウト等。成功扱いしない）",
    "UNSUPPORTED": "このチェックの対象外（入力領域外・比較モード外など）",
    "BLOCKED": "根拠資料や前提が欠けており判定しない",
    "ENGINE_MISMATCH": "SMT結果を具体評価器で再現できない（エンジン不整合）",
}


def _fmt_inputs(inputs: dict[str, Any]) -> str:
    return ", ".join(f"{k}={v}" for k, v in inputs.items())


def render_result(res: dict[str, Any]) -> str:
    lines = [
        f"[{res['status']}] {res['check_id']} ({res.get('check_type')}, {res.get('kind', '')})",
        f"  {STATUS_TEXT.get(res['status'], '')}",
    ]
    if res.get("hypothesis"):
        lines.append(f"  仮説: {res['hypothesis']}")
    lines.append(f"  モデル: {', '.join(res.get('model_versions', []))}"
                 + (f"  比較モード: {res['comparison_mode']}" if res.get("comparison_mode") else ""))
    lines.append(f"  solver: {res.get('solver_result')} ({res.get('elapsed_ms')} ms)")
    if res.get("expected_status"):
        ok = "OK" if res.get("expectation_met") else "MISMATCH"
        lines.append(f"  期待値: {res['expected_status']} -> {ok}")
    case = res.get("case")
    if case and case.get("instances"):
        for name, inst in case["instances"].items():
            lines.append(f"  [{name}] 入力: {_fmt_inputs(inst['inputs'])}")
            lines.append(f"  [{name}] 出力: {_fmt_inputs(inst['outputs'])}")
        if res.get("replay"):
            lines.append(f"  具体評価器での再実行: {res['replay']['status']}")
            for mm in res["replay"].get("mismatches", []):
                lines.append(f"    ! {mm}")
    if res.get("case") and res.get("check_type") == "version_unique":
        lines.append(f"  日付 {res['case']['date']} に適用されるモデル: {res['case']['matching_versions']}")
    for sub in res.get("layers", []):
        lines.append(f"  - layer {sub['layer']}: {sub['status']}")
    unreachable = res.get("unreachable_rules")
    if unreachable is not None:
        n = len(res.get("rules", []))
        lines.append(f"  到達可能な規則: {n - len(unreachable)}/{n}")
        for rid in unreachable:
            lines.append(f"    到達不能: {rid}")
    for lm in res.get("lemmas", []):
        used = "加えた" if lm["used"] == "yes" else "加えていない"
        lines.append(f"  補題 {lm['lemma']}: {lm['status']}（前提に{used}）")
    for c in res.get("contracts", []):
        lines.append(f"  - contract {c['contract']}: {c['status']}")
    for d in res.get("domain_differences", []):
        lines.append(f"  - {d['in']} の領域内で {d['not_in']} の領域外: {d['status']}")
    if res.get("note"):
        lines.append(f"  注記: {res['note']}")
    if res.get("comparison_note"):
        lines.append(f"  比較: {res['comparison_note']}")
    if res.get("review_required"):
        lines.append("  人間による確認が必要: " + "; ".join(res.get("review_reasons", [])))
    return "\n".join(lines)
