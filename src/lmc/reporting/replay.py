"""Offline re-execution of saved results (counterexamples and witnesses)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from lmc.checks.engine import Scope, _env_for, load_suite
from lmc.evaluator.concrete import EvalResult, eval_node, evaluate, from_json_value, to_json_value
from lmc.model.loader import Model, load_model


def _load_results(path: Path) -> list[dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict) and "results" in data:
        results: list[dict[str, Any]] = data["results"]
        return results
    if isinstance(data, dict):
        return [data]
    raise ValueError(f"{path}: not a result file")


def _resolve(p: str, base: Path) -> Path:
    cand = Path(p)
    if cand.is_absolute() and cand.exists():
        return cand
    for root in (Path.cwd(), base):
        if (root / cand).exists():
            return root / cand
    return cand


def _replay_case(res: dict[str, Any], base: Path) -> dict[str, Any]:
    problems: list[str] = []
    warnings: list[str] = []
    changed: list[Path] = []
    models: dict[str, Model] = {}
    for meta in res.get("models", []):
        if not meta.get("path"):
            continue
        mp = _resolve(meta["path"], base)
        if not mp.exists():
            return {"status": "BLOCKED", "problems": [f"model file not found: {meta['path']}"]}
        m = load_model(mp)
        if m.sha256 != meta.get("sha256") and mp not in changed:
            changed.append(mp)
            warnings.append(f"model {meta['path']} changed since the result was produced "
                            f"(sha256 {m.sha256[:12]} != {str(meta.get('sha256'))[:12]})")
        models[meta.get("alias") or ""] = m

    case = res.get("case") or {}
    instances = case.get("instances", {})
    shared = case.get("shared_inputs", [])
    overrides = {a: {k: from_json_value(v) for k, v in ov.items()}
                 for a, ov in (res.get("constant_overrides") or {}).items()}
    evals: dict[str, EvalResult] = {}
    for key, inst in instances.items():
        alias = "" if key == "model" else key
        im = models.get(alias)
        if im is None:
            problems.append(f"no model for instance {key}")
            continue
        inputs = {k: from_json_value(v) for k, v in inst["inputs"].items()}
        er = evaluate(im, inputs, overrides.get(alias))
        if not er.ok:
            problems.append(f"{key}: invalid stored inputs {er.input_errors}")
            continue
        for step in inst.get("trace", []):
            got = to_json_value(er.values.get(step["name"]))
            if got != step["value"]:
                problems.append(f"{key}: {step['name']} stored={step['value']!r} now={got!r}")
        evals[alias] = er

    suite_meta = res.get("suite") or {}
    check = None
    if suite_meta.get("path") and not problems:
        sp = _resolve(suite_meta["path"], base)
        if sp.exists():
            if hashlib.sha256(sp.read_bytes()).hexdigest() != suite_meta.get("sha256"):
                warnings.append("check suite changed since the result was produced")
            suite = load_suite(sp)
            check = next((c for c in suite["checks"] if c["id"] == res["check_id"]), None)
    status = res.get("status")
    if check is not None and evals and status in ("COUNTEREXAMPLE", "WITNESS"):
        scope = Scope(models, shared=set(shared), constant_overrides=overrides)
        env = _env_for(scope, evals)
        if "assume" in check:
            a = scope.parse(check["assume"], "assume")
            if not eval_node(a, env.__getitem__):
                problems.append("assumption no longer holds for the stored case")
        if "property" in check:
            p = scope.parse(check["property"], "property")
            pv = eval_node(p, env.__getitem__)
            if status == "COUNTEREXAMPLE" and pv:
                problems.append("property now holds for the stored counterexample")
            if status == "WITNESS" and not pv:
                problems.append("property no longer holds for the stored witness")
    if not instances:
        return {"status": "NO_CASE", "problems": problems,
                "warnings": [*warnings, "result has no concrete case to replay"]}
    if problems:
        status = "ENGINE_MISMATCH"
    elif changed:
        status = "MODEL_CHANGED"
    else:
        status = "REPRODUCED"
    return {
        "status": status,
        "problems": problems,
        "warnings": warnings,
    }


def replay_file(path: Path) -> list[dict[str, Any]]:
    out = []
    for res in _load_results(path):
        r = _replay_case(res, path.parent)
        out.append({"check_id": res.get("check_id"), "original_status": res.get("status"), **r})
    return out
