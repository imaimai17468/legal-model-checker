"""Differential tests: the concrete evaluator and the SMT compiler must agree.

For many concrete inputs (seeded random + boundary values) we fix the inputs inside Z3, ask for
the unique model of R(x, y) and compare every derived value and layer with the evaluator.
This is evidence of agreement, not a proof of compiler correctness.
"""

from __future__ import annotations

import random
from fractions import Fraction
from pathlib import Path
from typing import Any

import pytest
import z3
from hypothesis import given, settings
from hypothesis import strategies as st

from lmc.evaluator.concrete import eval_node, evaluate
from lmc.model.ast import SymbolInfo, parse_expr
from lmc.model.loader import Model, load_model
from lmc.solver.compile import compile_instance, compile_node, extract_instance

ROOT = Path(__file__).resolve().parents[2]
SEED = 20210301

MODELS = [
    "models/synthetic/benefit-adjustment.json",
    "models/synthetic/progressive-tax.json",
    "models/pension/dbp-fy2020.json",
    "models/child-support/before-2021-03.json",
    "models/child-support/after-2021-03.json",
    "models/child-support/counterfactual-adjustment-only.json",
]

BOUNDARY_INTS = [0, 1, 489999, 490000, 490001, 1919999, 1920000, 1920001, 2359999, 2360000]


def random_inputs(m: Model, rng: random.Random) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for n, d in m.inputs.items():
        if d.type == "Bool":
            out[n] = rng.random() < 0.5
        elif d.type == "Enum":
            out[n] = rng.choice(d.enum_values)
        else:
            lo = d.min if d.min is not None else -10_000_000
            hi = d.max if d.max is not None else 10_000_000
            if d.unit == "YYYYMMDD":
                y = rng.randint(max(lo // 10000, 1990), min(hi // 10000, 2030))
                v = y * 10000 + rng.randint(1, 12) * 100 + rng.randint(1, 31)
            elif d.unit == "YYYYMM":
                v = rng.randint(lo // 100, hi // 100) * 100 + rng.randint(1, 12)
            elif rng.random() < 0.3:
                v = rng.choice(BOUNDARY_INTS)
            else:
                v = rng.randint(lo, min(hi, lo + 3_000_000) if hi - lo > 3_000_000 else hi)
            out[n] = max(lo, min(hi, v))
    return out


def smt_values(m: Model, inputs: dict[str, Any]) -> dict[str, Any]:
    inst = compile_instance(m)
    s = z3.Solver()
    s.add(*inst.relation)
    for n, v in inputs.items():
        d = m.inputs[n]
        var = inst.vars[n]
        if d.type == "Enum":
            assert d.enum_values is not None
            s.add(var == d.enum_values.index(v))
        else:
            s.add(var == v)
    assert s.check() == z3.sat
    _, values = extract_instance(s.model(), inst)
    return values


@pytest.mark.parametrize("path", MODELS)
def test_models_agree_on_random_inputs(path: str) -> None:
    m = load_model(ROOT / path)
    rng = random.Random(SEED)
    for i in range(120):
        inputs = random_inputs(m, rng)
        res = evaluate(m, inputs)
        assert res.ok, res.input_errors
        smt = smt_values(m, inputs)
        diffs = {k: (v, res.values[k]) for k, v in smt.items() if res.values[k] != v}
        assert not diffs, f"case {i} seed {SEED}: {diffs} inputs={inputs}"


# --- random expressions over the arithmetic and rounding operators -----------------------------

def _lookup(n: str) -> SymbolInfo:
    return SymbolInfo(n, "Int", "1")


int_leaf = st.one_of(
    st.integers(-5000, 5000).map(lambda v: {"op": "const", "value": v}),
    st.sampled_from([{"op": "var", "name": "x"}, {"op": "var", "name": "y"}]),
)
rat_const = st.fractions(min_value=-50, max_value=50, max_denominator=40).map(
    lambda f: {"op": "const", "type": "Rational", "value": {"num": f.numerator,
                                                            "den": f.denominator}})


def exprs() -> st.SearchStrategy[dict[str, Any]]:
    return st.recursive(
        int_leaf,
        lambda inner: st.one_of(
            st.tuples(inner, inner).map(lambda t: {"op": "add", "args": list(t)}),
            st.tuples(inner, inner).map(lambda t: {"op": "sub", "args": list(t)}),
            st.tuples(inner, inner).map(lambda t: {"op": "max", "args": list(t)}),
            st.tuples(inner, st.integers(1, 37)).map(
                lambda t: {"op": "div", "args": [t[0], {"op": "const", "value": t[1]}]}),
            st.tuples(inner, st.integers(1, 37)).map(
                lambda t: {"op": "mod", "args": [t[0], {"op": "const", "value": t[1]}]}),
            st.tuples(rat_const, inner, st.sampled_from(["floor", "ceil", "half_up"]),
                      st.sampled_from([1, 10, 100])).map(
                lambda t: {"op": "round", "mode": t[2], "step": t[3],
                           "args": [{"op": "mul", "args": [t[0], t[1]]}]}),
        ),
        max_leaves=8,
    )


@settings(max_examples=300, deadline=None, derandomize=True)
@given(exprs(), st.integers(-100000, 100000), st.integers(-100000, 100000))
def test_random_expressions_agree(expr: dict[str, Any], x: int, y: int) -> None:
    node = parse_expr(expr, _lookup, "random")
    env = {"x": x, "y": y}
    concrete = eval_node(node, env.__getitem__)
    zx, zy = z3.Ints("x y")
    z = z3.simplify(compile_node(node, {"x": zx, "y": zy}.__getitem__))
    s = z3.Solver()
    r = z3.Int("r") if node.type == "Int" else z3.Real("r")
    s.add(zx == x, zy == y, r == z)
    assert s.check() == z3.sat
    v = s.model().eval(r)
    smt = v.as_long() if node.type == "Int" else Fraction(str(v.as_fraction()))
    assert smt == concrete, (expr, x, y)
