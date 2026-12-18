from __future__ import annotations

import pytest

from lmc.model.ast import ModelError
from lmc.model.loader import build_model
from tests.conftest import C, V, minimal_model, op


def test_minimal_model_loads() -> None:
    m = build_model(minimal_model())
    assert m.order.index("y") >= 0
    assert set(m.rules) == {"R.a", "R.b"}


@pytest.mark.parametrize(
    "expr, msg",
    [
        (op("add", V("x"), C(1, "JPY/month")), "unit mismatch"),
        (op("add", V("x"), C(True)), "numeric"),
        ({"op": "frobnicate", "args": []}, "unknown operator"),
        (op("add", V("x"), V("nope")), "unresolved variable"),
        (op("mul", V("x"), V("x")), "non-linear"),
        (op("div", V("x"), V("x")), "divisor must be a constant"),
        (op("div", V("x"), C(0)), "divisor must be positive"),
        ({"op": "reunit", "to": "JPY/month", "args": [V("x")]}, "reason"),
        ({"op": "const", "value": 1.5}, "floating point"),
        ({"op": "round", "mode": "banker", "args": [V("x")]}, "mode"),
    ],
)
def test_expression_errors(expr: dict, msg: str) -> None:
    raw = minimal_model(derived={"y": {"type": "Int", "unit": "JPY", "expr": expr}})
    with pytest.raises(ModelError, match=msg):
        build_model(raw)


def test_cycle_detection() -> None:
    raw = minimal_model(derived={
        "y": {"type": "Int", "unit": "JPY", "expr": op("add", V("z"), C(1, "JPY"))},
        "z": {"type": "Int", "unit": "JPY", "expr": op("add", V("y"), C(1, "JPY"))},
    })
    with pytest.raises(ModelError, match="cyclic dependency"):
        build_model(raw)


def test_duplicate_rule_and_override_cycle() -> None:
    raw = minimal_model()
    raw["rules"].append(dict(raw["rules"][0]))
    with pytest.raises(ModelError, match="duplicate rule id"):
        build_model(raw)
    raw = minimal_model()
    raw["rules"][0]["overrides"] = ["R.b"]
    raw["rules"][1]["overrides"] = ["R.a"]
    with pytest.raises(ModelError, match="cyclic override"):
        build_model(raw)


def test_statute_models_require_sources() -> None:
    raw = minimal_model(kind="statute")
    with pytest.raises(ModelError, match="must cite sources"):
        build_model(raw)


def test_unknown_source_and_expert_review_guard() -> None:
    raw = minimal_model()
    raw["rules"][0]["sources"] = ["missing"]
    with pytest.raises(ModelError, match="unknown source"):
        build_model(raw)
    raw = minimal_model()
    raw["sources"]["s"]["review_status"] = "expert_reviewed"
    with pytest.raises(ModelError, match="reviewed_by"):
        build_model(raw)


def test_domain_constraints_need_reason_and_only_inputs() -> None:
    raw = minimal_model(domain_constraints=[{"id": "d", "expr": op("ge", V("x"), C(0, "JPY"))}])
    with pytest.raises(ModelError, match="reason"):
        build_model(raw)
    raw = minimal_model(domain_constraints=[
        {"id": "d", "reason": "r", "expr": op("ge", V("y"), C(0, "JPY"))}])
    with pytest.raises(ModelError, match="only reference inputs"):
        build_model(raw)


def test_enum_literal_checked() -> None:
    raw = minimal_model()
    raw["rules"][0]["when"] = op("eq", V("L"), C("zzz"))
    with pytest.raises(ModelError):
        build_model(raw)


def test_layer_value_must_exist() -> None:
    raw = minimal_model()
    raw["rules"][0]["value"] = "c"
    with pytest.raises(ModelError, match="not in layer"):
        build_model(raw)
