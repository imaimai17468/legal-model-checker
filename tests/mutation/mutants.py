"""Mutation analysis of the child-support model.

Each mutant deliberately breaks one aspect of the after-2021-03 model (boundary, income
addition, adjustment scope, exception priority, enforcement date ...).  Mutants are labelled
``kind: mutated`` and are never mixed into results about the real statute.  For every mutant
we record which checks change status compared with the unmodified model.
"""

from __future__ import annotations

import copy
import importlib.util
import json
import shutil
from collections.abc import Callable
from pathlib import Path
from typing import Any

from lmc.checks.engine import RunConfig, run_single_suite
from lmc.diff.engine import run_diff_suite
from lmc.model.loader import load_model

ROOT = Path(__file__).resolve().parents[2]

_spec = importlib.util.spec_from_file_location("gen", ROOT / "tools/build_child_support_models.py")
assert _spec and _spec.loader
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)


def _rule(m: dict[str, Any], rid: str) -> dict[str, Any]:
    return next(r for r in m["rules"] if r["id"] == rid)


def _walk_replace(obj: Any, pred: Callable[[Any], bool], repl: Callable[[Any], Any]) -> Any:
    if pred(obj):
        return repl(obj)
    if isinstance(obj, dict):
        return {k: _walk_replace(v, pred, repl) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_walk_replace(v, pred, repl) for v in obj]
    return obj


def m_rate(m: dict[str, Any]) -> None:
    m["constants"]["partial_rate"]["value"] = "0.0230560"


def m_full_boundary(m: dict[str, Any]) -> None:
    w = _rule(m, "I9.full")["when"]
    w["args"][1]["op"] = "le"


def m_stop_limit(m: dict[str, Any]) -> None:
    m["constants"]["limit_stop_base"]["value"] = 1900000


def m_adjust_whole_pension(m: dict[str, Any]) -> None:
    # 子の加算部分（児童別の額と上限）ではなく、年金全体の月額相当と比べる
    m["derived"]["pension_compared_monthly"]["expr"] = {
        "op": "round", "mode": "half_up", "step": 10, "args": [{"op": "div", "args": [
            {"op": "reunit", "to": "JPY/month", "reason": "mutant", "args": [
                {"op": "var", "name": "pension.total_annual"}]},
            {"op": "const", "value": 12}]}]}


def m_drop_foster_override(m: dict[str, Any]) -> None:
    _rule(m, "X.foster")["overrides"] = []


def m_deadline(m: dict[str, Any]) -> None:
    m["constants"]["transition_deadline"]["value"] = 20210731


def m_transition_month(m: dict[str, Any]) -> None:
    m["constants"]["transition_first_month"]["value"] = 202102


def m_income_for_all(m: dict[str, Any]) -> None:
    d = m["derived"]["income_amount"]
    d["expr"] = _walk_replace(d["expr"], lambda o: isinstance(o, dict) and o.get("op") == "ite"
                              and o["args"][0] == {"op": "var", "name": "article_13_2_3_applies"},
                              lambda o: o["args"][1])


def m_no_income_inclusion(m: dict[str, Any]) -> None:
    d = m["derived"]["income_amount"]
    d["expr"] = _walk_replace(d["expr"], lambda o: isinstance(o, dict) and o.get("op") == "ite"
                              and o["args"][0] == {"op": "var", "name": "article_13_2_3_applies"},
                              lambda o: {"op": "const", "value": 0, "unit": "JPY/year"})


def m_father_livelihood(m: dict[str, Any]) -> None:
    w = _rule(m, "E.father")["when"]
    w["args"] = [a for a in w["args"]
                 if a != {"op": "var", "name": "claimant_shares_livelihood_with_child"}]
    m["rules"] = [r for r in m["rules"] if r["id"] != "N.father-no-livelihood"]


def m_pension_round_floor(m: dict[str, Any]) -> None:
    m["derived"]["pension_compared_monthly"]["expr"]["mode"] = "floor"


def m_eligibility_gap(m: dict[str, Any]) -> None:
    m["rules"] = [r for r in m["rules"] if r["id"] != "N.not-cared"]


MUTANTS: dict[str, tuple[str, Callable[[dict[str, Any]], None]]] = {
    "rate": ("施行令第2条の4第3項の率を 0.0230560 に誤る", m_rate),
    "full-boundary": ("全部支給の所得限度の比較 < を <= に誤る", m_full_boundary),
    "stop-limit": ("全部停止の所得限度 192万円 を 190万円 に誤る", m_stop_limit),
    "adjust-whole-pension": ("改正後も年金全体額で併給調整する", m_adjust_whole_pension),
    "drop-foster-override": ("里親委託の除外が支給要件を上書きしない", m_drop_foster_override),
    "deadline": ("経過措置の請求期限を 7月31日 に誤る", m_deadline),
    "transition-month": ("経過措置の支給開始月を 令和3年2月 に誤る", m_transition_month),
    "income-for-all": ("非課税年金を第13条の2第3項の適用の有無にかかわらず所得に算入", m_income_for_all),
    "no-income-inclusion": ("非課税年金を所得に算入しない（第6条の7の漏れ）", m_no_income_inclusion),
    "father-livelihood": ("父の生計同一要件を落とす", m_father_livelihood),
    "pension-round-floor": ("年金月額相当の端数処理を切り捨てに変える", m_pension_round_floor),
    "eligibility-gap": ("監護していない場合の不支給規則を削除", m_eligibility_gap),
}


def _status_map(results: list[dict[str, Any]]) -> dict[str, str]:
    return {r["check_id"]: r["status"] for r in results}


def run_suites(workdir: Path, after_raw: dict[str, Any]) -> dict[str, str]:
    (workdir / "models/child-support").mkdir(parents=True, exist_ok=True)
    (workdir / "models/pension").mkdir(parents=True, exist_ok=True)
    shutil.copy(ROOT / "models/pension/dbp-fy2020.json", workdir / "models/pension/")
    p = workdir / "models/child-support/after.json"
    p.write_text(json.dumps(after_raw, ensure_ascii=False), encoding="utf-8")
    m = load_model(p)
    before = load_model(ROOT / "models/child-support/before-2021-03.json")
    cfg = RunConfig(timeout_ms=60_000)
    statuses: dict[str, str] = {}
    for suite in ("structural", "temporal"):
        statuses.update({f"{suite}:{k}": v for k, v in _status_map(run_single_suite(
            m, ROOT / f"checks/child-support/{suite}.json", cfg,
            only=None if suite == "structural" else
            {c for c in _ids(suite) if c != "temporal.unique-version"})).items()})
    diff = run_diff_suite({"old": before, "new": m}, ROOT / "checks/child-support/amendment.json",
                          RunConfig(timeout_ms=60_000),
                          only={c for c in _ids("amendment") if "offset" not in c})
    statuses.update({f"amendment:{k}": v for k, v in _status_map(diff).items()})
    return statuses


def _ids(suite: str) -> list[str]:
    data = json.loads((ROOT / f"checks/child-support/{suite}.json").read_text())
    return [c["id"] for c in data["checks"]]


def analyse(tmp: Path, names: list[str] | None = None) -> dict[str, Any]:
    base_raw = gen.child_support_model("after")
    baseline = run_suites(tmp / "baseline", base_raw)
    report: dict[str, Any] = {"baseline": baseline, "mutants": {}}
    for name, (desc, fn) in MUTANTS.items():
        if names and name not in names:
            continue
        raw = copy.deepcopy(base_raw)
        raw["kind"] = "mutated"
        raw["version_id"] = f"mutated-{name}"
        before_mutation = copy.deepcopy(raw)
        fn(raw)
        if raw == before_mutation:
            raise AssertionError(f"mutant {name} did not change the model")
        statuses = run_suites(tmp / name, raw)
        killed = {k: {"baseline": baseline.get(k), "mutant": v}
                  for k, v in statuses.items() if baseline.get(k) != v}
        report["mutants"][name] = {"description": desc, "detected_by": killed,
                                   "detected": bool(killed)}
    return report
