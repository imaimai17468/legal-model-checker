from __future__ import annotations

from fractions import Fraction

import pytest

from lmc.evaluator.concrete import eval_node, evaluate
from lmc.model.ast import SymbolInfo, parse_expr
from lmc.model.loader import build_model
from tests.conftest import C, V, minimal_model, op


def _eval(expr: dict, env: dict) -> object:
    def lookup(n: str) -> SymbolInfo:
        v = env[n]
        if isinstance(v, Fraction):
            return SymbolInfo(n, "Rational", "1")
        return SymbolInfo(n, "Int", "1")

    node = parse_expr(expr, lookup, "test")
    return eval_node(node, env.__getitem__)


@pytest.mark.parametrize(
    "x, step, mode, expected",
    [
        (Fraction(14), 10, "half_up", 10), (Fraction(15), 10, "half_up", 20),
        (Fraction(149, 10), 10, "half_up", 10), (Fraction(-15), 10, "half_up", -10),
        (Fraction(19), 10, "floor", 10), (Fraction(-1), 10, "floor", -10),
        (Fraction(11), 10, "ceil", 20), (Fraction(-11), 10, "ceil", -10),
        (Fraction(1, 2), 1, "half_up", 1), (Fraction(49, 100), 1, "half_up", 0),
    ],
)
def test_round_semantics(x: Fraction, step: int, mode: str, expected: int) -> None:
    expr = {"op": "round", "mode": mode, "step": step, "args": [V("x")]}
    assert _eval(expr, {"x": x}) == expected


def test_integer_division_is_floor_and_mod_nonnegative() -> None:
    assert _eval(op("div", V("x"), C(12)), {"x": 1006600}) == 83883
    assert _eval(op("div", V("x"), C(12)), {"x": -1}) == -1
    assert _eval(op("mod", V("x"), C(12)), {"x": -1}) == 11


def test_rational_multiplication_is_exact() -> None:
    expr = op("mul", C("0.0230559", typ="Rational"), V("x"))
    assert _eval(expr, {"x": 1430000}) == Fraction(2305590, 100000) * 1430


def test_evaluate_reports_domain_and_layers() -> None:
    m = build_model(minimal_model())
    r = evaluate(m, {"x": 60})
    assert r.values["y"] == 70
    assert r.layers["L"].value == "b"
    assert r.domain_ok
    r = evaluate(m, {"x": 1000})
    assert not r.domain_ok and r.domain_violations


def test_evaluate_rejects_bad_inputs() -> None:
    m = build_model(minimal_model())
    assert evaluate(m, {"x": "1"}).input_errors
    assert evaluate(m, {}).input_errors
    assert evaluate(m, {"x": 1, "extra": 2}).input_errors


def test_coverage_gap_and_conflict_are_reported() -> None:
    raw = minimal_model()
    raw["rules"][1]["when"] = op("gt", V("x"), C(50, "JPY"))  # gap at x == 50
    m = build_model(raw)
    assert evaluate(m, {"x": 50}).layers["L"].value == "__NONE__"
    raw = minimal_model()
    raw["rules"][1]["when"] = op("ge", V("x"), C(40, "JPY"))  # overlap 40..49
    m = build_model(raw)
    assert evaluate(m, {"x": 45}).layers["L"].value == "__CONFLICT__"
