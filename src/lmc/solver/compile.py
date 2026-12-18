"""SMT compiler: translates the same typed AST used by the concrete evaluator into Z3.

The compiler is deliberately independent from the evaluator.  Agreement between the two is
checked by differential tests and by re-executing every SAT model concretely
(see :mod:`lmc.checks.engine`).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any

import z3

from lmc.model.ast import BOOL, ENUM, INT, RATIONAL, Node
from lmc.model.loader import (
    CONFLICT_VALUE,
    NONE_VALUE,
    Model,
    layer_enum_values,
)


def _real(e: z3.ExprRef) -> z3.ArithRef:
    if z3.is_int(e):
        return z3.ToReal(e)
    return e


def _frac(v: Fraction) -> z3.RatNumRef:
    return z3.RealVal(f"{v.numerator}/{v.denominator}")


def _lcm(a: int, b: int) -> int:
    from math import gcd

    return a * b // gcd(a, b)


def _scaled(node: Node, resolve: Callable[[str], z3.ExprRef]) -> tuple[z3.ArithRef, int] | None:
    """Return ``(e, d)`` with integer-valued ``e`` such that ``node == e / d``, or None.

    Used to compile rounding of rational expressions into integer division by constants, which
    keeps queries inside linear integer arithmetic instead of mixed integer/real arithmetic.
    """
    if node.type == INT and node.op not in ("const",):
        return compile_node(node, resolve), 1
    op = node.op
    if op == "const" and node.type in (INT, RATIONAL):
        f = Fraction(node.value)
        return z3.IntVal(f.numerator), f.denominator
    if op == "var":
        v = resolve(node.value)
        if z3.is_rational_value(v):  # named Rational constant
            return z3.IntVal(v.numerator_as_long()), v.denominator_as_long()
        return None  # Rational derived variables are not scaled
    if op in ("add", "sub", "min", "max", "ite"):
        parts = node.args[1:] if op == "ite" else node.args
        scaled = [_scaled(a, resolve) for a in parts]
        if any(x is None for x in scaled):
            return None
        d = 1
        for x in scaled:
            assert x is not None
            d = _lcm(d, x[1])
        terms = []
        for x in scaled:
            assert x is not None
            terms.append(x[0] * (d // x[1]) if d != x[1] else x[0])
        if op == "add":
            return z3.Sum(*terms), d
        if op == "sub":
            acc = terms[0]
            for t in terms[1:]:
                acc = acc - t
            return acc, d
        if op == "ite":
            return z3.If(compile_node(node.args[0], resolve), terms[0], terms[1]), d
        acc = terms[0]
        for t in terms[1:]:
            acc = z3.If(t < acc, t, acc) if op == "min" else z3.If(t > acc, t, acc)
        return acc, d
    if op == "neg":
        x = _scaled(node.args[0], resolve)
        return None if x is None else (-x[0], x[1])
    if op == "mul":
        scaled = [_scaled(a, resolve) for a in node.args]
        if any(x is None for x in scaled):
            return None
        e: z3.ArithRef = z3.IntVal(1)
        d = 1
        for x in scaled:
            assert x is not None
            e = e * x[0]
            d *= x[1]
        return e, d
    if op == "reunit":
        return _scaled(node.args[0], resolve)
    return None


def _round_int(e: z3.ArithRef, d: int, step: int, mode: str) -> z3.ArithRef:
    """step * round(e / (d*step)) for integer e, using Euclidean (floor) division."""
    q = d * step
    if mode == "floor":
        return z3.IntVal(step) * (e / z3.IntVal(q))
    if mode == "ceil":
        return -z3.IntVal(step) * ((-e) / z3.IntVal(q))
    return z3.IntVal(step) * ((2 * e + q) / z3.IntVal(2 * q))


def compile_node(node: Node, resolve: Callable[[str], z3.ExprRef]) -> z3.ExprRef:
    op = node.op
    if op == "round":
        sc = _scaled(node.args[0], resolve)
        if sc is not None:
            return _round_int(sc[0], sc[1], node.params["step"], node.params["mode"])
    if op == "const":
        if node.type == BOOL:
            return z3.BoolVal(node.value)
        if node.type == INT:
            return z3.IntVal(node.value)
        if node.type == RATIONAL:
            return _frac(Fraction(node.value))
        if node.type == ENUM:
            assert node.enum_values is not None
            return z3.IntVal(node.enum_values.index(node.value))
    if op == "var":
        v = resolve(node.value)
        if node.type == RATIONAL:
            return _real(v)
        return v
    args = [compile_node(a, resolve) for a in node.args]
    if op == "and":
        return z3.And(*args)
    if op == "or":
        return z3.Or(*args)
    if op == "not":
        return z3.Not(args[0])
    if op == "implies":
        return z3.Implies(args[0], args[1])
    if op == "ite":
        t, e = args[1], args[2]
        if node.type == RATIONAL:
            t, e = _real(t), _real(e)
        return z3.If(args[0], t, e)
    if op == "in":
        x = args[0]
        ev = node.args[0].enum_values
        assert ev is not None
        return z3.Or(*[x == ev.index(v) for v in node.params["values"]])
    if op in ("eq", "neq", "lt", "le", "gt", "ge"):
        a, b = args
        if RATIONAL in (node.args[0].type, node.args[1].type):
            a, b = _real(a), _real(b)
        return {
            "eq": lambda: a == b, "neq": lambda: a != b, "lt": lambda: a < b,
            "le": lambda: a <= b, "gt": lambda: a > b, "ge": lambda: a >= b,
        }[op]()
    if node.type == RATIONAL:
        args = [_real(a) for a in args]
    if op == "add":
        return z3.Sum(*args)
    if op == "sub":
        acc = args[0]
        for a in args[1:]:
            acc = acc - a
        return acc
    if op == "neg":
        return -args[0]
    if op == "mul":
        acc = args[0]
        for a in args[1:]:
            acc = acc * a
        return acc
    if op in ("min", "max"):
        acc = args[0]
        for a in args[1:]:
            acc = z3.If(a < acc, a, acc) if op == "min" else z3.If(a > acc, a, acc)
        return acc
    if op == "div":
        if node.type == INT:
            return args[0] / args[1]  # Euclidean == floor for positive divisors
        return _real(args[0]) / _real(args[1])
    if op == "mod":
        return args[0] % args[1]
    if op == "round":
        step = node.params["step"]
        q = _real(args[0]) / z3.RealVal(step)
        mode = node.params["mode"]
        if mode == "floor":
            return z3.IntVal(step) * z3.ToInt(q)
        if mode == "ceil":
            return -z3.IntVal(step) * z3.ToInt(-q)
        return z3.IntVal(step) * z3.ToInt(q + z3.RealVal("1/2"))
    if op == "reunit":
        return args[0]
    raise NotImplementedError(op)


def _mk_var(name: str, typ: str) -> z3.ExprRef:
    if typ == BOOL:
        return z3.Bool(name)
    if typ == RATIONAL:
        return z3.Real(name)
    return z3.Int(name)  # Int and Enum (enum values are encoded as indexes)


@dataclass
class Instance:
    """One copy of a model inside a solver query, with all symbols prefixed."""

    model: Model
    prefix: str
    vars: dict[str, z3.ExprRef]
    domain: list[tuple[str, z3.BoolRef]]
    relation: list[z3.BoolRef]
    rule_applies: dict[str, z3.BoolRef]
    rule_effective: dict[str, z3.BoolRef]
    shared: dict[str, z3.ExprRef] = field(default_factory=dict)

    def symbol(self, name: str) -> z3.ExprRef:
        return self.vars[name]


def compile_instance(
    model: Model,
    prefix: str = "",
    shared_inputs: Mapping[str, z3.ExprRef] | None = None,
    constant_overrides: Mapping[str, Any] | None = None,
) -> Instance:
    """Compile a model into prefixed Z3 variables, domain constraints and relation R(x, y)."""
    shared_inputs = shared_inputs or {}
    pre = f"{prefix}." if prefix else ""
    vars_: dict[str, z3.ExprRef] = {}
    domain: list[tuple[str, z3.BoolRef]] = []
    relation: list[z3.BoolRef] = []

    for name, d in model.inputs.items():
        v = shared_inputs.get(name)
        if v is None:
            v = _mk_var(pre + name, d.type)
        vars_[name] = v
        if d.type == ENUM:
            assert d.enum_values is not None
            domain.append((f"enum:{name}", z3.And(v >= 0, v < len(d.enum_values))))
        if d.min is not None:
            domain.append((f"range:{name}", v >= d.min))
        if d.max is not None:
            domain.append((f"range:{name}", v <= d.max))

    for name, c in model.constants.items():
        val = c.value
        if constant_overrides and name in constant_overrides:
            val = constant_overrides[name]
        if c.type == BOOL:
            vars_[name] = z3.BoolVal(val)
        elif c.type == INT:
            vars_[name] = z3.IntVal(val)
        else:
            vars_[name] = _frac(Fraction(val))

    # Layer variables exist up front so that derived values may depend on layers.
    for name in model.layers:
        vars_[name] = z3.Int(pre + name)

    rule_applies: dict[str, z3.BoolRef] = {}
    rule_effective: dict[str, z3.BoolRef] = {}

    for name in model.order:
        if name in model.derived:
            dd = model.derived[name]
            v = _mk_var(pre + name, dd.type)
            vars_[name] = v
            body = compile_node(dd.expr, vars_.__getitem__)
            if dd.type == RATIONAL:
                body = _real(body)
            relation.append(v == body)
            continue
        lay = model.layers[name]
        codes = layer_enum_values(lay)
        rules = model.rules_of(name)
        for r in rules:
            rule_applies[r.id] = compile_node(r.when, vars_.__getitem__)
        for r in rules:
            overriders = [o.id for o in rules if r.id in o.overrides]
            rule_effective[r.id] = z3.And(
                rule_applies[r.id], *[z3.Not(rule_applies[o]) for o in overriders]
            )
        has_value = {
            val: z3.Or(*[rule_effective[r.id] for r in rules if r.value == val], z3.BoolVal(False))
            for val in lay.values
        }
        count = z3.Sum(*[z3.If(h, 1, 0) for h in has_value.values()])
        chosen: z3.ArithRef = z3.IntVal(codes.index(CONFLICT_VALUE))
        for val in reversed(lay.values):
            chosen = z3.If(has_value[val], codes.index(val), chosen)
        definition = z3.If(count == 0, codes.index(NONE_VALUE),
                           z3.If(count > 1, codes.index(CONFLICT_VALUE), chosen))
        relation.append(vars_[name] == definition)

    return Instance(model, prefix, vars_, domain, relation, rule_applies, rule_effective)


def domain_constraints(inst: Instance) -> list[tuple[str, z3.BoolRef]]:
    out = list(inst.domain)
    for c in inst.model.domain_constraints:
        out.append((c.id, compile_node(c.expr, inst.vars.__getitem__)))
    return out


def extract_value(model: z3.ModelRef, var: z3.ExprRef, typ: str,
                  enum_values: tuple[str, ...] | None) -> Any:
    v = model.eval(var, model_completion=True)
    if typ == BOOL:
        return z3.is_true(v)
    if typ == RATIONAL:
        assert isinstance(v, z3.RatNumRef) or z3.is_int_value(v)
        if z3.is_int_value(v):
            return int(v.as_long())
        f = Fraction(v.numerator_as_long(), v.denominator_as_long())
        return int(f) if f.denominator == 1 else f
    iv = int(v.as_long())
    if typ == ENUM:
        assert enum_values is not None
        if 0 <= iv < len(enum_values):
            return enum_values[iv]
        return f"<invalid enum code {iv}>"
    return iv


def extract_instance(model: z3.ModelRef, inst: Instance) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (inputs, computed values) of an instance from a Z3 model."""
    m = inst.model
    inputs = {
        n: extract_value(model, inst.vars[n], d.type, d.enum_values) for n, d in m.inputs.items()
    }
    computed: dict[str, Any] = {}
    for n in m.order:
        if n in m.derived:
            d = m.derived[n]
            computed[n] = extract_value(model, inst.vars[n], d.type, d.expr.enum_values)
        else:
            computed[n] = extract_value(model, inst.vars[n], ENUM,
                                        layer_enum_values(m.layers[n]))
    return inputs, computed
