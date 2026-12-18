"""Check engine: composes independent hypotheses with one or more model instances.

Universal checks search ``D ∧ A ∧ R ∧ ¬P``; existential checks search ``D ∧ A ∧ R ∧ P``.
Before either, ``D ∧ A`` is checked so that an empty domain is reported as ``VACUOUS`` rather
than as success.  Every SAT model is re-executed by the concrete evaluator; any disagreement
is reported as ``ENGINE_MISMATCH``.
"""

from __future__ import annotations

import hashlib
import json
import time
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import z3

from lmc.evaluator.concrete import (
    EvalResult,
    eval_node,
    evaluate,
    trace_to_json,
)
from lmc.model.ast import BOOL, ModelError, Node, SymbolInfo, parse_expr
from lmc.model.loader import CONFLICT_VALUE, NONE_VALUE, Model, load_model
from lmc.paths import normalize
from lmc.solver.compile import (
    Instance,
    compile_instance,
    compile_node,
    domain_constraints,
    extract_instance,
)

RESULT_SCHEMA_VERSION = 1

SINGLE_CHECK_TYPES = {
    "domain_nonempty", "universal", "existential", "coverage", "exclusive", "reachability",
    "monotonic", "version_unique", "contract",
}
DIFF_CHECK_TYPES = {"diff_universal", "diff_existential", "diff_domain"}
CHECK_KINDS = ("structural", "statutory", "policy", "exploratory")
STATUSES = (
    "PROPERTY_HOLDS", "COUNTEREXAMPLE", "WITNESS", "NO_WITNESS", "VACUOUS", "INCONCLUSIVE",
    "UNSUPPORTED", "BLOCKED", "ENGINE_MISMATCH",
)


@dataclass
class RunConfig:
    timeout_ms: int = 30_000
    seed: int = 0
    smt2_dir: Path | None = None
    comparison_mode: str | None = None


@dataclass
class Scope:
    """A set of model instances that share some inputs inside one solver query."""

    models: dict[str, Model]  # alias -> model ('' for an unprefixed single model)
    shared: set[str] = field(default_factory=set)
    instances: dict[str, Instance] = field(default_factory=dict)
    shared_vars: dict[str, z3.ExprRef] = field(default_factory=dict)
    period_constraints: list[tuple[str, z3.BoolRef]] = field(default_factory=list)
    constant_overrides: dict[str, dict[str, Any]] = field(default_factory=dict)

    def build(self) -> None:
        for name in self.shared:
            first = next(m for m in self.models.values() if name in m.inputs)
            d = first.inputs[name]
            self.shared_vars[name] = z3.Bool(name) if d.type == BOOL else z3.Int(name)
        for alias, m in self.models.items():
            shared = {n: v for n, v in self.shared_vars.items() if n in m.inputs}
            self.instances[alias] = compile_instance(
                m, alias, shared, self.constant_overrides.get(alias)
            )

    def lookup(self, name: str) -> SymbolInfo:
        if "." in name:
            alias, sym = name.split(".", 1)
            if alias in self.models:
                return self.models[alias].symbol(sym)
            if "" not in self.models:
                raise KeyError(name)
            # A dotted name in a single-model scope is an imported symbol (alias.output).
        if "" in self.models:
            return self.models[""].symbol(name)
        if name in self.shared:
            m = next(m for m in self.models.values() if name in m.inputs)
            return m.symbol(name)
        raise KeyError(name)

    def resolve_z3(self, name: str) -> z3.ExprRef:
        if "." in name:
            alias, sym = name.split(".", 1)
            if alias in self.instances:
                return self.instances[alias].vars[sym]
        if "" in self.instances:
            return self.instances[""].vars[name]
        return self.shared_vars[name]

    def parse(self, raw: Any, where: str) -> Node:
        node = parse_expr(raw, self.lookup, where)
        if node.type != BOOL:
            raise ModelError(f"{where}: expression must be Bool")
        return node

    def base_constraints(self) -> list[tuple[str, z3.BoolRef]]:
        out: list[tuple[str, z3.BoolRef]] = []
        for alias, inst in self.instances.items():
            tag = f"{alias}:" if alias else ""
            out.extend((tag + cid, c) for cid, c in domain_constraints(inst))
        out.extend(self.period_constraints)
        return out

    def relation(self) -> list[z3.BoolRef]:
        out: list[z3.BoolRef] = []
        for inst in self.instances.values():
            out.extend(inst.relation)
        return out


def _sha256_file(p: Path | None) -> str | None:
    if p is None or not p.exists():
        return None
    return hashlib.sha256(p.read_bytes()).hexdigest()


def _solve(constraints: list[z3.BoolRef], cfg: RunConfig, smt2_name: str | None
           ) -> tuple[z3.CheckSatResult, z3.ModelRef | None, str, float, str | None]:
    s = z3.Solver()
    s.set("timeout", cfg.timeout_ms)
    s.set("random_seed", cfg.seed)
    s.add(*constraints)
    smt2_path = None
    if cfg.smt2_dir is not None and smt2_name:
        cfg.smt2_dir.mkdir(parents=True, exist_ok=True)
        path = cfg.smt2_dir / f"{smt2_name}.smt2"
        path.write_text(s.to_smt2(), encoding="utf-8")
        smt2_path = str(path)
    t0 = time.perf_counter()
    r = s.check()
    elapsed = (time.perf_counter() - t0) * 1000
    model = s.model() if r == z3.sat else None
    reason = s.reason_unknown() if r == z3.unknown else ""
    return r, model, reason, elapsed, smt2_path


def _env_for(scope: Scope, evals: Mapping[str, EvalResult]) -> dict[str, Any]:
    env: dict[str, Any] = {}
    for alias, res in evals.items():
        m = scope.models[alias]
        consts = {n: c.value for n, c in m.constants.items()}
        consts.update(scope.constant_overrides.get(alias, {}))
        full = {**consts, **res.inputs, **res.values}
        for k, v in full.items():
            env[f"{alias}.{k}" if alias else k] = v
        for k in scope.shared:
            if k in res.inputs:
                env[k] = res.inputs[k]
    return env


def _replay_instances(
    scope: Scope, zmodel: z3.ModelRef
) -> tuple[dict[str, EvalResult], dict[str, dict[str, Any]], list[str]]:
    evals: dict[str, EvalResult] = {}
    case: dict[str, dict[str, Any]] = {}
    mismatches: list[str] = []
    for alias, inst in scope.instances.items():
        inputs, smt_values = extract_instance(zmodel, inst)
        res = evaluate(inst.model, inputs, scope.constant_overrides.get(alias))
        if not res.ok:
            mismatches.append(f"{alias or 'model'}: invalid inputs from solver: {res.input_errors}")
            continue
        if not res.domain_ok:
            mismatches.append(f"{alias or 'model'}: solver inputs violate domain "
                              f"{res.domain_violations}")
        for k, v in smt_values.items():
            cv = res.values.get(k)
            if cv != v:
                mismatches.append(f"{alias or 'model'}: {k}: smt={v!r} concrete={cv!r}")
        evals[alias] = res
        case[alias or "model"] = trace_to_json(inst.model, res)
    return evals, case, mismatches


def _model_meta(scope: Scope) -> list[dict[str, Any]]:
    out = []
    for alias, m in scope.models.items():
        out.append({
            "alias": alias or None, "model_id": m.model_id, "version_id": m.version_id,
            "kind": m.kind, "path": str(m.path) if m.path else None, "sha256": m.sha256,
            "effective_period": m.effective_period,
        })
    return out


def _review_info(scope: Scope) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    for alias, m in scope.models.items():
        name = alias or m.version_id
        if m.kind in ("synthetic", "mutated", "counterfactual"):
            reasons.append(f"{name}: model kind is '{m.kind}' (not a historical statute model)")
        states = {s.get("review_status", "draft") for s in m.sources.values()}
        if states - {"expert_reviewed"}:
            reasons.append(f"{name}: sources not expert reviewed ({sorted(states)})")
        if m.assumptions:
            reasons.append(f"{name}: depends on {len(m.assumptions)} explicit model assumptions")
    return bool(reasons), reasons


def _base_result(check: dict[str, Any], scope: Scope, cfg: RunConfig) -> dict[str, Any]:
    review_required, reasons = _review_info(scope)
    return {
        "schema_version": RESULT_SCHEMA_VERSION,
        "check_id": check["id"],
        "check_type": check["check_type"],
        "kind": check.get("kind", "exploratory"),
        "hypothesis": check.get("hypothesis", check.get("description", "")),
        "rationale": check.get("rationale"),
        "check_sources": check.get("sources", []),
        "model_versions": [m.version_id for m in scope.models.values()],
        "models": _model_meta(scope),
        "comparison_mode": cfg.comparison_mode,
        "solver": {
            "name": "z3", "version": z3.get_version_string(), "timeout_ms": cfg.timeout_ms,
            "random_seed": cfg.seed,
        },
        "assumptions": {
            alias or "model": m.assumptions for alias, m in scope.models.items()
        },
        "unsupported_cases": {
            alias or "model": m.unsupported_cases for alias, m in scope.models.items()
        },
        "review_required": review_required,
        "review_reasons": reasons,
    }


def _domain_info(scope: Scope, assume: Node | None) -> dict[str, Any]:
    return {
        "constraints": [cid for cid, _ in scope.base_constraints()],
        "assumption": assume is not None,
    }


LEMMA_KEYS = ("check_type", "vary", "assume", "models")


def lemma_constraints(check: dict[str, Any], scope: Scope, suite_checks: dict[str, dict[str, Any]],
                      proven: dict[str, str]) -> tuple[list[z3.BoolRef], list[dict[str, str]]]:
    """Properties of lemma checks that were proven earlier in the same run.

    A lemma is sound to assume only if it was proven over exactly the same scope: same check type,
    same varied inputs, same assumption and same models.  Lemmas that did not hold are not used.
    """
    out: list[z3.BoolRef] = []
    used: list[dict[str, str]] = []
    for lid in check.get("lemmas", []):
        lemma = suite_checks.get(lid)
        if lemma is None:
            raise ModelError(f"{check['id']}: unknown lemma {lid!r}")
        for key in LEMMA_KEYS:
            if lemma.get(key) != check.get(key):
                raise ModelError(f"{check['id']}: lemma {lid} differs in '{key}'; a lemma must be "
                                 "proven over the same scope")
        status = proven.get(lid)
        used.append({"lemma": lid, "status": status or "NOT_RUN",
                     "used": "yes" if status == "PROPERTY_HOLDS" else "no"})
        if status == "PROPERTY_HOLDS":
            out.append(compile_node(scope.parse(lemma["property"], f"{lid}.property"),
                                    scope.resolve_z3))
    return out, used


def run_property_check(
    check: dict[str, Any], scope: Scope, cfg: RunConfig, existential: bool,
    lemmas: list[z3.BoolRef] | None = None,
) -> dict[str, Any]:
    res = _base_result(check, scope, cfg)
    cid = check["id"]
    assume = scope.parse(check["assume"], f"{cid}.assume") if "assume" in check else None
    prop = (scope.parse(check["property"], f"{cid}.property") if "property" in check
            else None)
    if prop is None:
        prop = Node("const", BOOL, "-", value=True, is_const=True)
    base = [c for _, c in scope.base_constraints()] + scope.relation()
    a = compile_node(assume, scope.resolve_z3) if assume is not None else z3.BoolVal(True)
    p = compile_node(prop, scope.resolve_z3)
    res["domain"] = _domain_info(scope, assume)

    r0, _, reason0, t0, _ = _solve(base + [a], cfg, None)
    res["domain"]["nonempty"] = {"sat": True, "unsat": False}.get(str(r0))
    if r0 == z3.unsat:
        res.update(status="VACUOUS", solver_result="unsat", elapsed_ms=round(t0, 2),
                   note="The domain together with the check assumptions is empty.")
        return res
    if r0 == z3.unknown:
        res.update(status="INCONCLUSIVE", solver_result="unknown", elapsed_ms=round(t0, 2),
                   note=f"domain non-emptiness unknown: {reason0}")
        return res

    goal = p if existential else z3.Not(p)
    r, zm, reason, elapsed, smt2 = _solve(base + [a, *(lemmas or []), goal], cfg, cid)
    res["solver_result"] = str(r)
    res["elapsed_ms"] = round(elapsed + t0, 2)
    res["smt2_path"] = smt2
    if r == z3.unknown:
        res.update(status="INCONCLUSIVE", note=f"solver returned unknown: {reason}")
        return res
    if r == z3.unsat:
        res["status"] = "NO_WITNESS" if existential else "PROPERTY_HOLDS"
        res["note"] = ("No case exists within the stated model, domain and assumptions."
                       if existential else
                       "Holds only for the stated model, domain and assumptions; this is not a "
                       "proof about the statute itself.")
        return res
    assert zm is not None
    evals, case, mismatches = _replay_instances(scope, zm)
    if not mismatches:
        env = _env_for(scope, evals)
        a_val = eval_node(assume, env.__getitem__) if assume is not None else True
        p_val = eval_node(prop, env.__getitem__)
        if not a_val:
            mismatches.append("concrete re-execution: assumption does not hold")
        if existential and not p_val:
            mismatches.append("concrete re-execution: property does not hold for witness")
        if not existential and p_val:
            mismatches.append("concrete re-execution: property holds for counterexample")
    res["case"] = {"instances": case, "shared_inputs": sorted(scope.shared)}
    res["replay"] = {"status": "ENGINE_MISMATCH" if mismatches else "REPRODUCED",
                     "mismatches": mismatches}
    if mismatches:
        res["status"] = "ENGINE_MISMATCH"
    else:
        res["status"] = "WITNESS" if existential else "COUNTEREXAMPLE"
        res["note"] = ("One example satisfying the stated conditions under the model's "
                       "assumptions (not necessarily minimal)." if existential else
                       "One input violating the property under the model's assumptions "
                       "(not necessarily minimal). Investigate whether the cause is the statute, "
                       "an intended policy exception, the model, or the data.")
    return res


def _layer_code(inst: Instance, layer: str, value: str) -> int:
    from lmc.model.loader import layer_enum_values

    return layer_enum_values(inst.model.layers[layer]).index(value)


def run_layer_check(check: dict[str, Any], scope: Scope, cfg: RunConfig) -> dict[str, Any]:
    """coverage / exclusive: search for a layer with no effective rule / conflicting rules."""
    res = _base_result(check, scope, cfg)
    cid = check["id"]
    inst = scope.instances[""]
    m = inst.model
    layers = check.get("layers") or list(m.layers)
    sentinel = NONE_VALUE if check["check_type"] == "coverage" else CONFLICT_VALUE
    assume = scope.parse(check["assume"], f"{cid}.assume") if "assume" in check else None
    a = compile_node(assume, scope.resolve_z3) if assume is not None else z3.BoolVal(True)
    base = [c for _, c in scope.base_constraints()] + scope.relation() + [a]
    res["domain"] = _domain_info(scope, assume)
    r0, _, reason0, t0, _ = _solve(base, cfg, None)
    res["domain"]["nonempty"] = {"sat": True, "unsat": False}.get(str(r0))
    if r0 != z3.sat:
        res.update(status="VACUOUS" if r0 == z3.unsat else "INCONCLUSIVE",
                   solver_result=str(r0), elapsed_ms=round(t0, 2))
        return res
    sub: list[dict[str, Any]] = []
    total = t0
    overall = "PROPERTY_HOLDS"
    for layer in layers:
        if layer not in m.layers:
            raise ModelError(f"{cid}: unknown layer {layer!r}")
        goal = inst.vars[layer] == _layer_code(inst, layer, sentinel)
        r, zm, reason, el, smt2 = _solve(base + [goal], cfg, f"{cid}.{layer}")
        total += el
        entry: dict[str, Any] = {"layer": layer, "solver_result": str(r), "smt2_path": smt2}
        if r == z3.unsat:
            entry["status"] = "PROPERTY_HOLDS"
        elif r == z3.unknown:
            entry["status"] = "INCONCLUSIVE"
            entry["note"] = reason
            if overall == "PROPERTY_HOLDS":
                overall = "INCONCLUSIVE"
        else:
            assert zm is not None
            evals, case, mismatches = _replay_instances(scope, zm)
            if not mismatches and evals[""].layers[layer].value != sentinel:
                mismatches.append(f"concrete layer {layer} is "
                                  f"{evals[''].layers[layer].value}, expected {sentinel}")
            entry["case"] = {"instances": case}
            entry["replay"] = {"status": "ENGINE_MISMATCH" if mismatches else "REPRODUCED",
                               "mismatches": mismatches}
            entry["status"] = "ENGINE_MISMATCH" if mismatches else "COUNTEREXAMPLE"
            if mismatches:
                overall = "ENGINE_MISMATCH"
            elif overall != "ENGINE_MISMATCH":
                overall = "COUNTEREXAMPLE"
        sub.append(entry)
    res.update(status=overall, solver_result="per-layer", elapsed_ms=round(total, 2),
               layers=sub)
    if overall == "COUNTEREXAMPLE":
        res["case"] = next(s["case"] for s in sub if s["status"] == "COUNTEREXAMPLE")
    return res


def run_reachability(check: dict[str, Any], scope: Scope, cfg: RunConfig) -> dict[str, Any]:
    res = _base_result(check, scope, cfg)
    cid = check["id"]
    inst = scope.instances[""]
    m = inst.model
    rules = check.get("rules") or list(m.rules)
    assume = scope.parse(check["assume"], f"{cid}.assume") if "assume" in check else None
    a = compile_node(assume, scope.resolve_z3) if assume is not None else z3.BoolVal(True)
    base = [c for _, c in scope.base_constraints()] + scope.relation() + [a]
    res["domain"] = _domain_info(scope, assume)
    sub: list[dict[str, Any]] = []
    total = 0.0
    unreachable: list[str] = []
    overall = "PROPERTY_HOLDS"
    for rid in rules:
        if rid not in m.rules:
            raise ModelError(f"{cid}: unknown rule {rid!r}")
        r, zm, reason, el, smt2 = _solve(base + [inst.rule_effective[rid]], cfg, f"{cid}.{rid}")
        total += el
        entry: dict[str, Any] = {"rule": rid, "solver_result": str(r), "smt2_path": smt2}
        if r == z3.sat:
            assert zm is not None
            evals, case, mismatches = _replay_instances(scope, zm)
            if not mismatches:
                lt = evals[""].layers[m.rules[rid].layer]
                if rid not in lt.effective:
                    mismatches.append(f"concrete re-execution: rule {rid} not effective")
            entry["status"] = "ENGINE_MISMATCH" if mismatches else "WITNESS"
            entry["witness_inputs"] = case["model"]["inputs"]
            entry["replay"] = {"status": "ENGINE_MISMATCH" if mismatches else "REPRODUCED",
                               "mismatches": mismatches}
            if mismatches:
                overall = "ENGINE_MISMATCH"
        elif r == z3.unsat:
            entry["status"] = "NO_WITNESS"
            unreachable.append(rid)
            if overall == "PROPERTY_HOLDS":
                overall = "COUNTEREXAMPLE"
        else:
            entry["status"] = "INCONCLUSIVE"
            entry["note"] = reason
            if overall == "PROPERTY_HOLDS":
                overall = "INCONCLUSIVE"
        sub.append(entry)
    res.update(status=overall, solver_result="per-rule", elapsed_ms=round(total, 2), rules=sub,
               unreachable_rules=unreachable)
    if unreachable:
        res["note"] = "Rules that are never effective in the domain: " + ", ".join(unreachable)
    return res


def run_contracts(check: dict[str, Any], scope: Scope, cfg: RunConfig) -> dict[str, Any]:
    """Verify that the domain of an importing model implies every contract obligation."""
    res = _base_result(check, scope, cfg)
    cid = check["id"]
    inst = scope.instances[""]
    m = inst.model
    base = [c for _, c in scope.base_constraints()] + scope.relation()
    res["domain"] = _domain_info(scope, None)
    res["imported_models"] = m.imported_models
    sub: list[dict[str, Any]] = []
    overall = "PROPERTY_HOLDS"
    total = 0.0
    if not m.contracts:
        res.update(status="VACUOUS", solver_result="none", elapsed_ms=0.0,
                   note="The model declares no contract obligations (no imports).")
        return res
    for c in m.contracts:
        goal = z3.Not(compile_node(c.expr, inst.vars.__getitem__))
        r, zm, reason, el, smt2 = _solve(base + [goal], cfg, f"{cid}.{c.id}")
        total += el
        entry: dict[str, Any] = {"contract": c.id, "reason": c.reason, "solver_result": str(r),
                                 "smt2_path": smt2}
        if r == z3.unsat:
            entry["status"] = "PROPERTY_HOLDS"
        elif r == z3.unknown:
            entry["status"] = "INCONCLUSIVE"
            entry["note"] = reason
            if overall == "PROPERTY_HOLDS":
                overall = "INCONCLUSIVE"
        else:
            assert zm is not None
            evals, case, mismatches = _replay_instances(scope, zm)
            if not mismatches:
                env = _env_for(scope, evals)
                if eval_node(c.expr, env.__getitem__):
                    mismatches.append(f"concrete re-execution: contract {c.id} holds")
            entry["status"] = "ENGINE_MISMATCH" if mismatches else "COUNTEREXAMPLE"
            entry["case"] = {"instances": case}
            entry["replay"] = {"status": "ENGINE_MISMATCH" if mismatches else "REPRODUCED",
                               "mismatches": mismatches}
            overall = "ENGINE_MISMATCH" if mismatches else (
                overall if overall == "ENGINE_MISMATCH" else "COUNTEREXAMPLE")
        sub.append(entry)
    res.update(status=overall, solver_result="per-contract", elapsed_ms=round(total, 2),
               contracts=sub)
    return res


# --- version selection ------------------------------------------------------------------------


def _date_int(s: str) -> int:
    y, mo, d = s.split("-")
    return int(y) * 10000 + int(mo) * 100 + int(d)


def _valid_date(y: z3.ArithRef, mo: z3.ArithRef, d: z3.ArithRef) -> z3.BoolRef:
    leap = z3.And(y % 4 == 0, z3.Or(y % 100 != 0, y % 400 == 0))
    dim = z3.If(mo == 2, z3.If(leap, 29, 28),
                z3.If(z3.Or(mo == 4, mo == 6, mo == 9, mo == 11), 30, 31))
    return z3.And(mo >= 1, mo <= 12, d >= 1, d <= dim)


def run_version_unique(check: dict[str, Any], suite_dir: Path, cfg: RunConfig) -> dict[str, Any]:
    cid = check["id"]
    vs_path = normalize(suite_dir / check["version_set"])
    vs = json.loads(vs_path.read_text(encoding="utf-8"))
    entries = []
    for v in vs["versions"]:
        mp = normalize(vs_path.parent / v["model"])
        m = load_model(mp)
        entries.append((m, mp))
    y, mo, d = z3.Ints("year month day")
    date = y * 10000 + mo * 100 + d
    lo = _date_int(check["range"]["from"])
    hi = _date_int(check["range"]["to"])
    covers = []
    for m, _ in entries:
        f, t = m.effective_period.get("from"), m.effective_period.get("to")
        conds = []
        if f:
            conds.append(date >= _date_int(f))
        if t:
            conds.append(date <= _date_int(t))
        covers.append(z3.And(*conds) if conds else z3.BoolVal(True))
    count = z3.Sum(*[z3.If(c, 1, 0) for c in covers])
    base = [_valid_date(y, mo, d), date >= lo, date <= hi, y >= 1900, y <= 2200]
    r, zm, reason, el, smt2 = _solve(base + [count != 1], cfg, cid)
    res: dict[str, Any] = {
        "schema_version": RESULT_SCHEMA_VERSION, "check_id": cid,
        "check_type": "version_unique", "kind": check.get("kind", "structural"),
        "hypothesis": check.get("hypothesis", ""),
        "version_set": {"path": str(vs_path), "sha256": _sha256_file(vs_path)},
        "models": [{"model_id": m.model_id, "version_id": m.version_id, "path": str(p),
                    "sha256": m.sha256, "effective_period": m.effective_period}
                   for m, p in entries],
        "model_versions": [m.version_id for m, _ in entries],
        "range": check["range"], "solver_result": str(r), "elapsed_ms": round(el, 2),
        "smt2_path": smt2,
        "solver": {"name": "z3", "version": z3.get_version_string(),
                   "timeout_ms": cfg.timeout_ms, "random_seed": cfg.seed},
        "review_required": True,
        "review_reasons": ["version periods are model data; verify against enforcement dates"],
    }
    if r == z3.unsat:
        res["status"] = "PROPERTY_HOLDS"
    elif r == z3.unknown:
        res.update(status="INCONCLUSIVE", note=reason)
    else:
        assert zm is not None
        yy, mm, dd = (zm.eval(v, model_completion=True).as_long() for v in (y, mo, d))
        di = yy * 10000 + mm * 100 + dd
        matching = []
        for m, _ in entries:
            f, t = m.effective_period.get("from"), m.effective_period.get("to")
            if (not f or di >= _date_int(f)) and (not t or di <= _date_int(t)):
                matching.append(m.version_id)
        res["status"] = "COUNTEREXAMPLE" if len(matching) != 1 else "ENGINE_MISMATCH"
        res["case"] = {"date": f"{yy:04d}-{mm:02d}-{dd:02d}", "matching_versions": matching}
        res["replay"] = {"status": "REPRODUCED" if len(matching) != 1 else "ENGINE_MISMATCH",
                         "mismatches": []}
    return res


# --- period handling for historical comparisons ------------------------------------------------


def period_constraint(m: Model, inst: Instance) -> z3.BoolRef | None:
    ji = m.judgment_input
    if ji is None:
        return None
    unit = m.inputs[ji].unit
    v = inst.vars[ji]
    f, t = m.effective_period.get("from"), m.effective_period.get("to")
    conds = []
    if unit == "YYYYMM":
        if f:
            fi = _date_int(f)
            # month M is in force if its first day is on/after 'from'
            conds.append(v * 100 + 1 >= fi)
        if t:
            conds.append(v * 100 + 1 <= _date_int(t))
    elif unit == "YYYYMMDD":
        if f:
            conds.append(v >= _date_int(f))
        if t:
            conds.append(v <= _date_int(t))
    else:
        raise ModelError(f"{m.label}: judgment_input unit must be YYYYMM or YYYYMMDD")
    return z3.And(*conds) if conds else None


# --- suites -----------------------------------------------------------------------------------


def load_suite(path: Path) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1:
        raise ModelError(f"{path}: unsupported suite schema_version")
    ids = [c.get("id") for c in data.get("checks", [])]
    if len(ids) != len(set(ids)):
        raise ModelError(f"{path}: duplicate check ids")
    for c in data.get("checks", []):
        if "id" not in c or "check_type" not in c:
            raise ModelError(f"{path}: every check needs 'id' and 'check_type'")
        if c["check_type"] not in SINGLE_CHECK_TYPES | DIFF_CHECK_TYPES:
            raise ModelError(f"{path}: check {c['id']}: unknown check_type {c['check_type']!r}")
        if c.get("kind", "exploratory") not in CHECK_KINDS:
            raise ModelError(f"{path}: check {c['id']}: kind must be one of {CHECK_KINDS}")
    return data


def _attach_suite_meta(res: dict[str, Any], suite_path: Path, suite: dict[str, Any],
                       check: dict[str, Any]) -> dict[str, Any]:
    res["suite"] = {"suite_id": suite.get("suite_id"), "path": str(suite_path),
                    "sha256": _sha256_file(suite_path)}
    expect = check.get("expect")
    if isinstance(expect, dict):
        versions = res.get("model_versions") or []
        expect = expect.get(versions[0]) if versions else None
        if expect is None:
            expect = check["expect"].get("default")
    if expect is not None:
        res["expected_status"] = expect
        res["expectation_met"] = res["status"] == expect
    return res


def run_single_suite(model: Model, suite_path: Path, cfg: RunConfig,
                     only: set[str] | None = None) -> list[dict[str, Any]]:
    suite = load_suite(suite_path)
    results: list[dict[str, Any]] = []
    suite_checks = {c["id"]: c for c in suite["checks"]}
    proven: dict[str, str] = {}
    if only:  # lemmas of selected checks are run too
        only = set(only) | {lid for c in suite["checks"] if c["id"] in only
                            for lid in c.get("lemmas", [])}
    for check in suite["checks"]:
        if only and check["id"] not in only:
            continue
        ct = check["check_type"]
        if ct in DIFF_CHECK_TYPES:
            raise ModelError(f"check {check['id']} is a diff check; use 'lmc diff'")
        if ct == "version_unique":
            res = run_version_unique(check, suite_path.parent, cfg)
        elif ct == "monotonic":
            res = run_monotonic(model, check, cfg, suite_checks, proven)
        else:
            scope = Scope({"": model})
            scope.build()
            if ct in ("coverage", "exclusive"):
                res = run_layer_check(check, scope, cfg)
            elif ct == "reachability":
                res = run_reachability(check, scope, cfg)
            elif ct == "contract":
                res = run_contracts(check, scope, cfg)
            elif ct == "domain_nonempty":
                res = run_property_check(check, scope, cfg, existential=True)
            else:
                res = run_property_check(check, scope, cfg, existential=(ct == "existential"))
        proven[check["id"]] = res["status"]
        results.append(_attach_suite_meta(res, suite_path, suite, check))
    return results


def run_monotonic(model: Model, check: dict[str, Any], cfg: RunConfig,
                  suite_checks: dict[str, dict[str, Any]] | None = None,
                  proven: dict[str, str] | None = None) -> dict[str, Any]:
    vary = set(check.get("vary", []))
    unknown = vary - set(model.inputs)
    if not vary or unknown:
        raise ModelError(f"{check['id']}: 'vary' must list existing inputs (unknown: {unknown})")
    scope = Scope({"a": model, "b": model}, shared=set(model.inputs) - vary)
    scope.build()
    lemmas, used = lemma_constraints(check, scope, suite_checks or {}, proven or {})
    res = run_property_check(check, scope, cfg, existential=False, lemmas=lemmas)
    if used:
        res["lemmas"] = used
    res["vary"] = sorted(vary)
    res["fixed_inputs"] = sorted(scope.shared)
    return res
