"""Concrete evaluator: executes a model on concrete inputs and returns a full trace.

Semantics are defined here and mirrored exactly by :mod:`lmc.solver.compile`:

* ``div`` on two Ints is floor division (divisors are positive constants, so this equals the
  Euclidean division used by SMT-LIB); if either side is Rational the division is exact.
* ``mod`` is the non-negative remainder for a positive divisor.
* ``round(x, step, mode)`` returns ``step * floor(x/step)`` (floor), ``step * ceil(x/step)``
  (ceil) or ``step * floor(x/step + 1/2)`` (half_up, i.e. halves round towards +infinity).
* Rationals are exact :class:`fractions.Fraction`; floats never appear.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

from lmc.model.ast import BOOL, ENUM, INT, ModelError, Node
from lmc.model.loader import CONFLICT_VALUE, NONE_VALUE, Model


class EvalError(RuntimeError):
    pass


def _num(v: Any) -> int | Fraction:
    if isinstance(v, bool) or not isinstance(v, int | Fraction):
        raise EvalError(f"expected a number, got {v!r}")
    return v


def _normalize(v: int | Fraction) -> int | Fraction:
    if isinstance(v, Fraction) and v.denominator == 1:
        return int(v)
    return v


def eval_node(node: Node, lookup: Callable[[str], Any]) -> Any:
    op = node.op
    if op == "const":
        return node.value
    if op == "var":
        return lookup(node.value)
    if op == "and":
        return all(eval_node(a, lookup) for a in node.args)
    if op == "or":
        return any(eval_node(a, lookup) for a in node.args)
    if op == "not":
        return not eval_node(node.args[0], lookup)
    if op == "implies":
        return (not eval_node(node.args[0], lookup)) or bool(eval_node(node.args[1], lookup))
    if op == "ite":
        return eval_node(node.args[1] if eval_node(node.args[0], lookup) else node.args[2], lookup)
    if op == "in":
        return eval_node(node.args[0], lookup) in node.params["values"]
    vals = [eval_node(a, lookup) for a in node.args]
    if op == "eq":
        return vals[0] == vals[1]
    if op == "neq":
        return vals[0] != vals[1]
    if op in ("lt", "le", "gt", "ge"):
        a, b = _num(vals[0]), _num(vals[1])
        return {"lt": a < b, "le": a <= b, "gt": a > b, "ge": a >= b}[op]
    if op == "add":
        return _normalize(sum((_num(v) for v in vals), start=0))
    if op == "sub":
        acc = _num(vals[0])
        for v in vals[1:]:
            acc = acc - _num(v)
        return _normalize(acc)
    if op == "neg":
        return -_num(vals[0])
    if op == "mul":
        prod: int | Fraction = 1
        for v in vals:
            prod = prod * _num(v)
        return _normalize(prod)
    if op == "min":
        return min(_num(v) for v in vals)
    if op == "max":
        return max(_num(v) for v in vals)
    if op == "div":
        a, b = _num(vals[0]), _num(vals[1])
        if b == 0:
            raise EvalError("division by zero")
        if node.type == INT:
            assert isinstance(a, int) and isinstance(b, int)
            if b < 0:
                raise EvalError("negative divisor")
            return a // b
        return _normalize(Fraction(a) / Fraction(b))
    if op == "mod":
        a, b = _num(vals[0]), _num(vals[1])
        assert isinstance(a, int) and isinstance(b, int)
        if b <= 0:
            raise EvalError("non-positive modulus")
        return a % b
    if op == "round":
        x = Fraction(_num(vals[0]))
        step = node.params["step"]
        mode = node.params["mode"]
        q = x / step
        if mode == "floor":
            return step * math.floor(q)
        if mode == "ceil":
            return step * math.ceil(q)
        return step * math.floor(q + Fraction(1, 2))
    if op == "reunit":
        return vals[0]
    raise EvalError(f"operator {op!r} not supported by evaluator")


@dataclass
class LayerTrace:
    layer: str
    value: str
    applicable: list[str]
    overridden: list[str]
    effective: list[str]


@dataclass
class EvalResult:
    inputs: dict[str, Any]
    values: dict[str, Any]
    layers: dict[str, LayerTrace]
    domain_ok: bool
    domain_violations: list[str]
    input_errors: list[str]
    diagnostics: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.input_errors


def check_inputs(model: Model, inputs: Mapping[str, Any]) -> list[str]:
    errors: list[str] = []
    for name, d in model.inputs.items():
        if name not in inputs:
            errors.append(f"missing input {name}")
            continue
        v = inputs[name]
        if d.type == BOOL and not isinstance(v, bool):
            errors.append(f"input {name} must be Bool, got {v!r}")
        elif d.type == INT:
            if isinstance(v, bool) or not isinstance(v, int):
                errors.append(f"input {name} must be Int, got {v!r}")
        elif d.type == ENUM and v not in (d.enum_values or ()):
            errors.append(f"input {name} must be one of {list(d.enum_values or ())}, got {v!r}")
    for name in inputs:
        if name not in model.inputs:
            errors.append(f"unknown input {name}")
    return errors


def input_range_violations(model: Model, inputs: Mapping[str, Any]) -> list[str]:
    out: list[str] = []
    for name, d in model.inputs.items():
        v = inputs.get(name)
        if d.type == INT and isinstance(v, int):
            if d.min is not None and v < d.min:
                out.append(f"range:{name} ({v} < min {d.min})")
            if d.max is not None and v > d.max:
                out.append(f"range:{name} ({v} > max {d.max})")
    return out


def evaluate(
    model: Model,
    inputs: Mapping[str, Any],
    constant_overrides: Mapping[str, Any] | None = None,
) -> EvalResult:
    errors = check_inputs(model, inputs)
    if errors:
        return EvalResult(dict(inputs), {}, {}, False, [], errors)
    consts = {n: c.value for n, c in model.constants.items()}
    if constant_overrides:
        consts.update(constant_overrides)
    env: dict[str, Any] = {**consts, **inputs}

    def lookup(name: str) -> Any:
        if name not in env:
            raise ModelError(f"value of {name!r} requested before it was computed")
        return env[name]

    violations = input_range_violations(model, inputs)
    for c in model.domain_constraints:
        if not eval_node(c.expr, lookup):
            violations.append(c.id)

    layers: dict[str, LayerTrace] = {}
    diagnostics: list[str] = []
    for name in model.order:
        if name in model.derived:
            env[name] = eval_node(model.derived[name].expr, lookup)
            continue
        rules = model.rules_of(name)
        applicable = [r.id for r in rules if eval_node(r.when, lookup)]
        overridden = [
            rid for rid in applicable
            if any(rid in model.rules[o].overrides for o in applicable)
        ]
        effective = [rid for rid in applicable if rid not in overridden]
        values = sorted({model.rules[rid].value for rid in effective})
        if not values:
            value = NONE_VALUE
            diagnostics.append(f"layer {name}: no effective rule (coverage gap)")
        elif len(values) > 1:
            value = CONFLICT_VALUE
            diagnostics.append(f"layer {name}: conflicting effective rules {effective}")
        else:
            value = values[0]
        env[name] = value
        layers[name] = LayerTrace(name, value, applicable, overridden, effective)

    computed = {n: env[n] for n in model.order}
    return EvalResult(dict(inputs), computed, layers, not violations, violations, [],
                      diagnostics)


def to_json_value(v: Any) -> Any:
    if isinstance(v, Fraction):
        return {"num": v.numerator, "den": v.denominator}
    return v


def from_json_value(v: Any) -> Any:
    if isinstance(v, dict) and set(v) == {"num", "den"}:
        return Fraction(v["num"], v["den"])
    return v


def trace_to_json(model: Model, res: EvalResult) -> dict[str, Any]:
    steps: list[dict[str, Any]] = []
    for name in model.order:
        if name in model.derived:
            d = model.derived[name]
            steps.append({
                "name": name, "kind": "derived", "value": to_json_value(res.values.get(name)),
                "unit": d.unit, "description": d.description, "sources": list(d.sources),
            })
        else:
            lt = res.layers[name]
            steps.append({
                "name": name, "kind": "layer", "value": lt.value,
                "applicable_rules": lt.applicable, "overridden_rules": lt.overridden,
                "effective_rules": [
                    {"id": rid, "value": model.rules[rid].value,
                     "description": model.rules[rid].description,
                     "sources": list(model.rules[rid].sources)}
                    for rid in lt.effective
                ],
            })
    return {
        "inputs": {k: to_json_value(v) for k, v in res.inputs.items()},
        "outputs": {o: to_json_value(res.values.get(o)) for o in model.outputs},
        "domain_ok": res.domain_ok,
        "domain_violations": res.domain_violations,
        "diagnostics": res.diagnostics,
        "trace": steps,
    }
