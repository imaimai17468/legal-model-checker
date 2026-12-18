"""Load, validate and normalize JSON legal models.

A model is pure data.  The engine never contains statute specific logic; everything about a
statute (thresholds, amounts, conditions, sources) lives in the model JSON.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field
from fractions import Fraction
from graphlib import CycleError, TopologicalSorter
from pathlib import Path
from typing import Any

from lmc.model.ast import (
    BOOL,
    DIMENSIONLESS,
    ENUM,
    INT,
    NO_UNIT,
    RATIONAL,
    ModelError,
    Node,
    SymbolInfo,
    parse_expr,
)
from lmc.model.imports import expand_imports

SCHEMA_VERSION = 1
MODEL_KINDS = ("synthetic", "mutated", "statute", "counterfactual")
INPUT_ORIGINS = ("formal", "external_fact", "assumption")
SOURCE_KINDS = ("statute", "regulation", "supplementary", "official_guidance", "model_assumption")
REVIEW_STATES = ("draft", "source_checked", "interpretation_review_needed", "expert_reviewed")
TYPES = (BOOL, INT, RATIONAL, ENUM)

# Layer sentinels used when no rule or conflicting rules are effective.
NONE_VALUE = "__NONE__"
CONFLICT_VALUE = "__CONFLICT__"


@dataclass(frozen=True)
class InputDef:
    name: str
    type: str
    unit: str
    enum_values: tuple[str, ...] | None
    min: int | None
    max: int | None
    origin: str
    description: str
    sources: tuple[str, ...]


@dataclass(frozen=True)
class ConstantDef:
    name: str
    type: str
    unit: str
    value: Any
    description: str
    sources: tuple[str, ...]


@dataclass(frozen=True)
class DomainConstraint:
    id: str
    expr: Node
    reason: str
    sources: tuple[str, ...]


@dataclass(frozen=True)
class DerivedDef:
    name: str
    type: str
    unit: str
    expr: Node
    description: str
    sources: tuple[str, ...]


@dataclass(frozen=True)
class LayerDef:
    name: str
    values: tuple[str, ...]
    description: str


@dataclass(frozen=True)
class RuleDef:
    id: str
    layer: str
    value: str
    when: Node
    overrides: tuple[str, ...]
    description: str
    sources: tuple[str, ...]


@dataclass
class Model:
    path: Path | None
    sha256: str
    raw: dict[str, Any]
    model_id: str
    version_id: str
    kind: str
    effective_period: dict[str, str | None]
    judgment_input: str | None
    sources: dict[str, dict[str, Any]]
    inputs: dict[str, InputDef]
    constants: dict[str, ConstantDef]
    domain_constraints: list[DomainConstraint]
    derived: dict[str, DerivedDef]
    layers: dict[str, LayerDef]
    rules: dict[str, RuleDef]
    outputs: list[str]
    assumptions: list[dict[str, Any]]
    unsupported_cases: list[dict[str, Any]]
    contracts: list[DomainConstraint] = field(default_factory=list)
    imported_models: list[dict[str, Any]] = field(default_factory=list)
    # Topologically sorted evaluation order over derived values and layers.
    order: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def symbol(self, name: str) -> SymbolInfo:
        if name in self.inputs:
            i = self.inputs[name]
            return SymbolInfo(name, i.type, i.unit, i.enum_values, "input")
        if name in self.constants:
            c = self.constants[name]
            return SymbolInfo(name, c.type, c.unit, None, "constant", c.value)
        if name in self.derived:
            d = self.derived[name]
            return SymbolInfo(name, d.type, d.unit, d.expr.enum_values, "derived")
        if name in self.layers:
            lay = self.layers[name]
            return SymbolInfo(name, ENUM, NO_UNIT, layer_enum_values(lay), "layer")
        raise KeyError(name)

    def all_symbols(self) -> list[str]:
        return [*self.inputs, *self.constants, *self.derived, *self.layers]

    def rules_of(self, layer: str) -> list[RuleDef]:
        return [r for r in self.rules.values() if r.layer == layer]

    @property
    def label(self) -> str:
        return f"{self.model_id}@{self.version_id}"


def layer_enum_values(layer: LayerDef) -> tuple[str, ...]:
    return (*layer.values, NONE_VALUE, CONFLICT_VALUE)


def _req(obj: dict[str, Any], key: str, where: str) -> Any:
    if key not in obj:
        raise ModelError(f"{where}: missing required field '{key}'")
    return obj[key]


def _sources(obj: dict[str, Any], where: str, known: dict[str, Any]) -> tuple[str, ...]:
    srcs = obj.get("sources", [])
    if not isinstance(srcs, list) or not all(isinstance(s, str) for s in srcs):
        raise ModelError(f"{where}: 'sources' must be a list of source ids")
    for s in srcs:
        if s not in known:
            raise ModelError(f"{where}: unknown source id {s!r}")
    return tuple(srcs)


def _const_value(typ: str, raw: Any, where: str) -> Any:
    if typ == BOOL and isinstance(raw, bool):
        return raw
    if typ == INT and isinstance(raw, int) and not isinstance(raw, bool):
        return raw
    if typ == RATIONAL:
        if isinstance(raw, dict):
            return Fraction(int(raw["num"]), int(raw["den"]))
        if isinstance(raw, int | str) and not isinstance(raw, bool):
            return Fraction(str(raw))
    raise ModelError(f"{where}: value {raw!r} is not a valid {typ} (floats are not allowed)")


def load_model(path: str | Path) -> Model:
    p = Path(path)
    data = p.read_bytes()
    try:
        raw = json.loads(data)
    except json.JSONDecodeError as e:
        raise ModelError(f"{p}: invalid JSON: {e}") from e
    digest = hashlib.sha256(data).hexdigest()
    raw = expand_imports(raw, p.parent)
    for imp in raw.get("imported_models", []):
        digest = hashlib.sha256(
            (digest + hashlib.sha256(Path(imp["path"]).read_bytes()).hexdigest()).encode()
        ).hexdigest()
    return build_model(raw, path=p, sha256=digest)


def build_model(raw: dict[str, Any], path: Path | None = None, sha256: str = "") -> Model:
    if not sha256:
        sha256 = hashlib.sha256(json.dumps(raw, sort_keys=True).encode()).hexdigest()
    where = str(path) if path else "<model>"
    if raw.get("schema_version") != SCHEMA_VERSION:
        raise ModelError(f"{where}: unsupported schema_version {raw.get('schema_version')!r}")
    model_id = _req(raw, "model_id", where)
    version_id = _req(raw, "version_id", where)
    kind = raw.get("kind", "synthetic")
    if kind not in MODEL_KINDS:
        raise ModelError(f"{where}: kind must be one of {MODEL_KINDS}")
    period = raw.get("effective_period", {"from": None, "to": None})
    sources = raw.get("sources", {})
    if not isinstance(sources, dict):
        raise ModelError(f"{where}: 'sources' must be an object keyed by source id")
    for sid, s in sources.items():
        sw = f"{where}: source {sid}"
        if s.get("kind") not in SOURCE_KINDS:
            raise ModelError(f"{sw}: kind must be one of {SOURCE_KINDS}")
        rs = s.get("review_status", "draft")
        if rs not in REVIEW_STATES:
            raise ModelError(f"{sw}: review_status must be one of {REVIEW_STATES}")
        if rs == "expert_reviewed" and not s.get("reviewed_by"):
            raise ModelError(f"{sw}: expert_reviewed requires 'reviewed_by'")
        if s["kind"] in ("statute", "regulation", "supplementary") and not s.get("location"):
            raise ModelError(f"{sw}: statutory sources need a 'location' (条・項・号)")

    names: dict[str, str] = {}

    def claim(name: str, what: str) -> None:
        if name in names:
            raise ModelError(f"{where}: name {name!r} defined as both {names[name]} and {what}")
        names[name] = what

    inputs: dict[str, InputDef] = {}
    for name, d in raw.get("inputs", {}).items():
        w = f"{where}: input {name}"
        claim(name, "input")
        typ = _req(d, "type", w)
        if typ not in TYPES:
            raise ModelError(f"{w}: unknown type {typ!r}")
        if typ == RATIONAL:
            raise ModelError(f"{w}: Rational inputs are not supported; use Int with a unit")
        enum_values = tuple(d["values"]) if typ == ENUM else None
        if typ == ENUM and (not enum_values or len(set(enum_values)) != len(enum_values)):
            raise ModelError(f"{w}: Enum input needs unique non-empty 'values'")
        unit = NO_UNIT if typ in (BOOL, ENUM) else d.get("unit", DIMENSIONLESS)
        origin = d.get("origin", "formal")
        if origin not in INPUT_ORIGINS:
            raise ModelError(f"{w}: origin must be one of {INPUT_ORIGINS}")
        srcs = _sources(d, w, sources)
        if origin != "formal" and not srcs and kind == "statute":
            raise ModelError(f"{w}: {origin} inputs of a statute model must cite sources")
        lo, hi = d.get("min"), d.get("max")
        if typ != INT and (lo is not None or hi is not None):
            raise ModelError(f"{w}: min/max only allowed for Int")
        if lo is not None and hi is not None and lo > hi:
            raise ModelError(f"{w}: min > max")
        inputs[name] = InputDef(name, typ, unit, enum_values, lo, hi, origin,
                                d.get("description", ""), srcs)

    constants: dict[str, ConstantDef] = {}
    for name, d in raw.get("constants", {}).items():
        w = f"{where}: constant {name}"
        claim(name, "constant")
        typ = _req(d, "type", w)
        if typ not in (BOOL, INT, RATIONAL):
            raise ModelError(f"{w}: constants must be Bool, Int or Rational")
        value = _const_value(typ, _req(d, "value", w), w)
        unit = NO_UNIT if typ == BOOL else d.get("unit", DIMENSIONLESS)
        srcs = _sources(d, w, sources)
        if kind == "statute" and not srcs:
            raise ModelError(f"{w}: constants of a statute model must cite sources")
        constants[name] = ConstantDef(name, typ, unit, value, d.get("description", ""), srcs)

    layers: dict[str, LayerDef] = {}
    for name, d in raw.get("layers", {}).items():
        w = f"{where}: layer {name}"
        claim(name, "layer")
        vals = tuple(_req(d, "values", w))
        if not vals or len(set(vals)) != len(vals):
            raise ModelError(f"{w}: layer needs unique non-empty values")
        if NONE_VALUE in vals or CONFLICT_VALUE in vals:
            raise ModelError(f"{w}: reserved value used")
        layers[name] = LayerDef(name, vals, d.get("description", ""))

    derived_raw: dict[str, dict[str, Any]] = raw.get("derived", {})
    for name in derived_raw:
        claim(name, "derived")

    model = Model(
        path=path, sha256=sha256, raw=raw, model_id=model_id, version_id=version_id, kind=kind,
        effective_period=period, judgment_input=raw.get("judgment_input"), sources=sources,
        inputs=inputs, constants=constants, domain_constraints=[], derived={}, layers=layers,
        rules={}, outputs=list(raw.get("outputs", [])),
        assumptions=list(raw.get("assumptions", [])),
        unsupported_cases=list(raw.get("unsupported_cases", [])),
    )

    # Derived values may reference each other; declare their types first so that forward
    # references type-check, then parse.
    declared: dict[str, SymbolInfo] = {}
    for name, d in derived_raw.items():
        w = f"{where}: derived {name}"
        typ = _req(d, "type", w)
        if typ not in TYPES:
            raise ModelError(f"{w}: unknown type {typ!r}")
        unit = NO_UNIT if typ in (BOOL, ENUM) else d.get("unit", DIMENSIONLESS)
        ev = tuple(d["values"]) if typ == ENUM else None
        declared[name] = SymbolInfo(name, typ, unit, ev, "derived")

    def lookup(name: str) -> SymbolInfo:
        if name in declared:
            return declared[name]
        return model.symbol(name)

    def const_lookup(name: str) -> Any:
        return constants[name].value

    for name, d in derived_raw.items():
        w = f"{where}: derived {name}"
        expr = parse_expr(_req(d, "expr", w), lookup, w, const_lookup)
        info = declared[name]
        if expr.type != info.type and not (info.type == RATIONAL and expr.type == INT):
            raise ModelError(f"{w}: declared {info.type} but expression is {expr.type}")
        if info.type not in (BOOL, ENUM) and expr.unit != info.unit:
            raise ModelError(f"{w}: declared unit {info.unit!r} but expression has {expr.unit!r}")
        if info.type == ENUM and expr.enum_values != info.enum_values:
            raise ModelError(f"{w}: enum values differ from declaration")
        srcs = _sources(d, w, sources)
        if kind == "statute" and not srcs:
            raise ModelError(f"{w}: derived values of a statute model must cite sources")
        model.derived[name] = DerivedDef(name, info.type, info.unit, expr,
                                         d.get("description", ""), srcs)

    for i, d in enumerate(raw.get("domain_constraints", [])):
        cid = d.get("id", f"domain[{i}]")
        w = f"{where}: domain constraint {cid}"
        expr = parse_expr(_req(d, "expr", w), lookup, w, const_lookup)
        if expr.type != BOOL:
            raise ModelError(f"{w}: must be Bool")
        bad = {v for v in expr.free_vars() if v in model.derived or v in model.layers}
        if bad:
            raise ModelError(f"{w}: domain constraints may only reference inputs/constants, "
                             f"not {sorted(bad)}")
        reason = d.get("reason", "")
        if not reason.strip():
            raise ModelError(f"{w}: every domain constraint needs a 'reason'")
        model.domain_constraints.append(DomainConstraint(cid, expr, reason,
                                                         _sources(d, w, sources)))

    for d in raw.get("contracts", []):
        cid = _req(d, "id", where)
        w = f"{where}: contract {cid}"
        expr = parse_expr(_req(d, "expr", w), lookup, w, const_lookup)
        if expr.type != BOOL:
            raise ModelError(f"{w}: must be Bool")
        model.contracts.append(DomainConstraint(cid, expr, d.get("reason", ""), ()))
    model.imported_models = list(raw.get("imported_models", []))

    for d in raw.get("rules", []):
        rid = _req(d, "id", where)
        w = f"{where}: rule {rid}"
        if rid in model.rules:
            raise ModelError(f"{w}: duplicate rule id")
        layer = _req(d, "layer", w)
        if layer not in layers:
            raise ModelError(f"{w}: unknown layer {layer!r}")
        value = _req(d, "value", w)
        if value not in layers[layer].values:
            raise ModelError(f"{w}: value {value!r} not in layer {layer} values")
        when = parse_expr(_req(d, "when", w), lookup, w, const_lookup)
        if when.type != BOOL:
            raise ModelError(f"{w}: 'when' must be Bool")
        srcs = _sources(d, w, sources)
        if kind == "statute" and not srcs:
            raise ModelError(f"{w}: rules of a statute model must cite sources")
        model.rules[rid] = RuleDef(rid, layer, value, when, tuple(d.get("overrides", [])),
                                   d.get("description", ""), srcs)
    for r in model.rules.values():
        for o in r.overrides:
            if o not in model.rules:
                raise ModelError(f"{where}: rule {r.id} overrides unknown rule {o!r}")
            if model.rules[o].layer != r.layer:
                raise ModelError(f"{where}: rule {r.id} overrides rule {o} of another layer")
    # Override relation must be acyclic.
    try:
        list(TopologicalSorter({r.id: set(r.overrides) for r in model.rules.values()})
             .static_order())
    except CycleError as e:
        raise ModelError(f"{where}: cyclic override relation: {e.args[1]}") from None
    for name in layers:
        if not model.rules_of(name):
            raise ModelError(f"{where}: layer {name} has no rules")

    # Dependency graph over derived values and layers.
    graph: dict[str, set[str]] = {}
    computed = set(model.derived) | set(model.layers)
    for name, dd in model.derived.items():
        graph[name] = {v for v in dd.expr.free_vars() if v in computed}
    for name in model.layers:
        deps: set[str] = set()
        for r in model.rules_of(name):
            deps |= {v for v in r.when.free_vars() if v in computed}
        graph[name] = deps
    try:
        model.order = list(TopologicalSorter(graph).static_order())
    except CycleError as e:
        raise ModelError(f"{where}: cyclic dependency among derived values/layers: "
                         f"{' -> '.join(e.args[1])}") from None

    for o in model.outputs:
        if o not in computed:
            raise ModelError(f"{where}: output {o!r} is not a derived value or layer")
    ji = model.judgment_input
    if ji is not None and ji not in inputs:
        raise ModelError(f"{where}: judgment_input {ji!r} is not an input")
    for u in model.unsupported_cases:
        ex = u.get("excluded_by")
        if ex and ex not in {c.id for c in model.domain_constraints}:
            raise ModelError(f"{where}: unsupported case {u.get('id')} references unknown "
                             f"domain constraint {ex!r}")

    # Soft diagnostics.
    used: set[str] = set()
    for dd in model.derived.values():
        used |= dd.expr.free_vars()
    for r in model.rules.values():
        used |= r.when.free_vars()
    for c in model.domain_constraints:
        used |= c.expr.free_vars()
    used |= set(model.outputs)
    for name in model.inputs:
        if name not in used:
            model.warnings.append(f"input {name} is never used")
    for name in model.constants:
        if name not in used:
            model.warnings.append(f"constant {name} is never used")
    if kind == "statute":
        for sid, s in sources.items():
            if s.get("review_status", "draft") != "expert_reviewed":
                model.warnings.append(f"source {sid} is not expert reviewed "
                                      f"({s.get('review_status', 'draft')})")
                break
    return model
