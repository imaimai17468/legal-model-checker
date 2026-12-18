"""Diff engine: composes two or more model versions over shared facts.

Shared inputs (same name, type, unit and enum values) are a single solver variable in all
instances.  Inputs present in only one model, and judgment dates in historical mode, are left
unshared and reported.  ``controlled`` mode evaluates identical hypothetical facts under each
rule set and ignores effective periods; ``historical`` mode constrains each instance to its own
effective period.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import z3

from lmc.checks.engine import (
    DIFF_CHECK_TYPES,
    RESULT_SCHEMA_VERSION,
    RunConfig,
    Scope,
    _attach_suite_meta,
    _base_result,
    _solve,
    load_suite,
    period_constraint,
    run_property_check,
)
from lmc.evaluator.concrete import evaluate, to_json_value
from lmc.model.ast import ModelError
from lmc.model.loader import Model, load_model
from lmc.paths import normalize
from lmc.solver.compile import compile_node, domain_constraints, extract_instance


def build_diff_scope(models: dict[str, Model], suite: dict[str, Any], mode: str) -> Scope:
    if mode not in ("historical", "controlled"):
        raise ModelError("comparison mode must be 'historical' or 'controlled'")
    common: set[str] | None = None
    for m in models.values():
        names = set(m.inputs)
        common = names if common is None else common & names
    assert common is not None
    shared = set()
    for n in common:
        defs = [m.inputs[n] for m in models.values()]
        if all((d.type, d.unit, d.enum_values) == (defs[0].type, defs[0].unit,
                                                    defs[0].enum_values) for d in defs):
            shared.add(n)
    shared -= set(suite.get("unshared_inputs", []))
    if mode == "historical":
        for m in models.values():
            if m.judgment_input:
                shared.discard(m.judgment_input)
    overrides: dict[str, dict[str, Any]] = {}
    ref_alias = suite.get("controlled_constants_from")
    if mode == "controlled" and ref_alias:
        ref = models[ref_alias]
        for alias, m in models.items():
            if alias == ref_alias:
                continue
            ov = {}
            for n, c in m.constants.items():
                rc = ref.constants.get(n)
                if rc is not None and (rc.type, rc.unit) == (c.type, c.unit) and rc.value != c.value:
                    ov[n] = rc.value
            overrides[alias] = ov
    scope = Scope(dict(models), shared=shared, constant_overrides=overrides)
    scope.build()
    if mode == "historical":
        for alias, m in models.items():
            pc = period_constraint(m, scope.instances[alias])
            if pc is not None:
                scope.period_constraints.append((f"{alias}:effective_period", pc))
    return scope


def run_diff_suite(models: dict[str, Model], suite_path: Path, cfg: RunConfig,
                   only: set[str] | None = None) -> list[dict[str, Any]]:
    suite = load_suite(suite_path)
    mode = cfg.comparison_mode or suite.get("comparison_mode", "controlled")
    cfg.comparison_mode = mode
    for alias, rel in suite.get("models", {}).items():
        if alias not in models:
            models[alias] = load_model(normalize(suite_path.parent / rel))
    results: list[dict[str, Any]] = []
    for check in suite["checks"]:
        if only and check["id"] not in only:
            continue
        ct = check["check_type"]
        if ct not in DIFF_CHECK_TYPES:
            raise ModelError(f"check {check['id']} is not a diff check")
        aliases = check.get("models")
        sub = {a: models[a] for a in aliases} if aliases else dict(models)
        modes = check.get("comparison_modes")
        if modes and mode not in modes:
            res = {
                "schema_version": RESULT_SCHEMA_VERSION, "check_id": check["id"],
                "check_type": ct, "kind": check.get("kind", "exploratory"),
                "hypothesis": check.get("hypothesis", ""), "status": "UNSUPPORTED",
                "solver_result": None, "comparison_mode": mode,
                "model_versions": [m.version_id for m in sub.values()],
                "note": f"This check is defined only for comparison modes {modes}.",
            }
            res = _attach_suite_meta(res, suite_path, suite, check)
            res.pop("expectation_met", None)  # expectations apply only to the declared modes
            results.append(res)
            continue
        scope = build_diff_scope(sub, suite, mode)
        bridge = [scope.parse(b, f"{check['id']}.bridge") for b in suite.get("bridge", [])
                  if all(v.split(".")[0] in sub for v in _vars_of(b) if "." in v)]
        for i, b in enumerate(bridge):
            scope.period_constraints.append((f"bridge[{i}]", compile_node(b, scope.resolve_z3)))
        if ct == "diff_domain":
            res = run_diff_domain(check, scope, cfg)
        else:
            res = run_property_check(check, scope, cfg, existential=(ct == "diff_existential"))
        res["shared_inputs"] = sorted(scope.shared)
        res["unshared_inputs"] = {
            a: sorted(set(m.inputs) - scope.shared) for a, m in sub.items()
        }
        res["constant_overrides"] = {
            a: {k: to_json_value(v) for k, v in ov.items()}
            for a, ov in scope.constant_overrides.items()
        }
        if mode == "controlled":
            res["comparison_note"] = (
                "Controlled comparison: identical hypothetical facts evaluated under each rule "
                "set, ignoring effective periods. This is not a historical determination.")
        else:
            res["comparison_note"] = (
                "Historical comparison: each instance's judgment date is constrained to its own "
                "effective period.")
        results.append(_attach_suite_meta(res, suite_path, suite, check))
    return results


def _vars_of(raw: Any) -> set[str]:
    out: set[str] = set()
    if isinstance(raw, dict):
        if raw.get("op") == "var":
            out.add(raw["name"])
        for a in raw.get("args", []):
            out |= _vars_of(a)
    return out


def run_diff_domain(check: dict[str, Any], scope: Scope, cfg: RunConfig) -> dict[str, Any]:
    """Report shared inputs accepted by one model's domain but not the other's."""
    res = _base_result(check, scope, cfg)
    aliases = list(scope.instances)
    per: dict[str, list[tuple[str, z3.BoolRef]]] = {
        a: [(cid, c) for cid, c in domain_constraints(scope.instances[a])] for a in aliases
    }
    sub = []
    overall = "PROPERTY_HOLDS"
    total = 0.0
    periods = [c for _, c in scope.period_constraints]
    for a in aliases:
        for b in aliases:
            if a == b:
                continue
            in_a = z3.And(*[c for _, c in per[a]])
            in_b = z3.And(*[c for _, c in per[b]])
            # Inputs that only model b has are existentially quantified: a shared input is
            # outside b's domain only if no value of b's own inputs puts it inside.
            own_b = [scope.instances[b].vars[n] for n in scope.instances[b].model.inputs
                     if n not in scope.shared]
            if own_b:
                in_b = z3.Exists(own_b, in_b)
            r, zm, reason, el, _ = _solve(periods + [in_a, z3.Not(in_b)], cfg, None)
            total += el
            entry: dict[str, Any] = {"in": a, "not_in": b, "solver_result": str(r)}
            if r == z3.sat:
                assert zm is not None
                inputs, _ = extract_instance(zm, scope.instances[b])
                rb = evaluate(scope.instances[b].model, inputs)
                entry["status"] = "WITNESS"
                entry["example_violations_in_" + b] = rb.domain_violations
                entry["example_inputs"] = {k: to_json_value(v) for k, v in inputs.items()}
                overall = "COUNTEREXAMPLE"
            elif r == z3.unsat:
                entry["status"] = "NO_WITNESS"
            else:
                entry["status"] = "INCONCLUSIVE"
                entry["note"] = reason
            sub.append(entry)
    res.update(status=overall, solver_result="per-pair", elapsed_ms=round(total, 2),
               domain_differences=sub)
    return res
