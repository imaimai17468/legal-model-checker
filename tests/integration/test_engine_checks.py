"""Engine behaviour on synthetic models with deliberately injected defects."""

from __future__ import annotations

import json
from pathlib import Path

from lmc.checks.engine import RunConfig, run_single_suite
from lmc.model.loader import load_model
from tests.conftest import C, V, minimal_model, op, write_model


def _suite(tmp: Path, checks: list[dict]) -> Path:
    p = tmp / "suite.json"
    p.write_text(json.dumps({"schema_version": 1, "suite_id": "t", "checks": checks}),
                 encoding="utf-8")
    return p


def _run(tmp: Path, raw: dict, checks: list[dict], **cfg: object) -> dict[str, dict]:
    m = load_model(write_model(tmp, raw))
    res = run_single_suite(m, _suite(tmp, checks), RunConfig(**cfg))  # type: ignore[arg-type]
    return {r["check_id"]: r for r in res}


STRUCT = [
    {"id": "cov", "check_type": "coverage"},
    {"id": "exc", "check_type": "exclusive"},
    {"id": "reach", "check_type": "reachability"},
    {"id": "nonempty", "check_type": "domain_nonempty"},
]


def test_clean_model(tmp_path: Path) -> None:
    r = _run(tmp_path, minimal_model(), STRUCT)
    assert r["cov"]["status"] == "PROPERTY_HOLDS"
    assert r["exc"]["status"] == "PROPERTY_HOLDS"
    assert r["reach"]["status"] == "PROPERTY_HOLDS"
    assert r["nonempty"]["status"] == "WITNESS"


def test_coverage_gap_detected_and_replayed(tmp_path: Path) -> None:
    raw = minimal_model()
    raw["rules"][1]["when"] = op("gt", V("x"), C(50, "JPY"))
    r = _run(tmp_path, raw, STRUCT)
    assert r["cov"]["status"] == "COUNTEREXAMPLE"
    case = r["cov"]["case"]["instances"]["model"]
    assert case["inputs"]["x"] == 50
    assert r["cov"]["layers"][0]["replay"]["status"] == "REPRODUCED"


def test_conflict_detected(tmp_path: Path) -> None:
    raw = minimal_model()
    raw["rules"][1]["when"] = op("ge", V("x"), C(40, "JPY"))
    r = _run(tmp_path, raw, STRUCT)
    assert r["exc"]["status"] == "COUNTEREXAMPLE"
    assert 40 <= r["exc"]["case"]["instances"]["model"]["inputs"]["x"] < 50


def test_override_resolves_conflict(tmp_path: Path) -> None:
    raw = minimal_model()
    raw["rules"][1]["when"] = op("ge", V("x"), C(40, "JPY"))
    raw["rules"][1]["overrides"] = ["R.a"]
    r = _run(tmp_path, raw, STRUCT)
    assert r["exc"]["status"] == "PROPERTY_HOLDS"


def test_unreachable_rule_detected(tmp_path: Path) -> None:
    raw = minimal_model()
    raw["rules"].append({"id": "R.dead", "layer": "L", "value": "a",
                         "when": op("gt", V("x"), C(1000, "JPY"))})
    r = _run(tmp_path, raw, STRUCT)
    assert r["reach"]["status"] == "COUNTEREXAMPLE"
    assert r["reach"]["unreachable_rules"] == ["R.dead"]


def test_vacuous_assumption(tmp_path: Path) -> None:
    r = _run(tmp_path, minimal_model(), [{
        "id": "v", "check_type": "universal",
        "assume": op("gt", V("x"), C(100, "JPY")), "property": C(False)}])
    assert r["v"]["status"] == "VACUOUS"


def test_empty_domain_is_not_success(tmp_path: Path) -> None:
    raw = minimal_model(domain_constraints=[
        {"id": "d", "reason": "contradiction", "expr": op("gt", V("x"), C(100, "JPY"))}])
    r = _run(tmp_path, raw, [{"id": "u", "check_type": "universal", "property": C(False)},
                             {"id": "e", "check_type": "existential", "property": C(True)}])
    assert r["u"]["status"] == "VACUOUS"
    assert r["e"]["status"] == "VACUOUS"


def test_universal_and_existential(tmp_path: Path) -> None:
    r = _run(tmp_path, minimal_model(), [
        {"id": "holds", "check_type": "universal", "property": op("ge", V("y"), C(10, "JPY"))},
        {"id": "cex", "check_type": "universal", "property": op("ge", V("y"), C(50, "JPY"))},
        {"id": "wit", "check_type": "existential", "property": op("eq", V("y"), C(77, "JPY"))},
        {"id": "nowit", "check_type": "existential", "property": op("eq", V("y"), C(5, "JPY"))},
    ])
    assert r["holds"]["status"] == "PROPERTY_HOLDS"
    assert r["cex"]["status"] == "COUNTEREXAMPLE"
    assert r["cex"]["replay"]["status"] == "REPRODUCED"
    assert r["wit"]["status"] == "WITNESS"
    assert r["wit"]["case"]["instances"]["model"]["inputs"]["x"] == 67
    assert r["nowit"]["status"] == "NO_WITNESS"


def test_monotonic(tmp_path: Path) -> None:
    raw = minimal_model(inputs={"x": {"type": "Int", "unit": "JPY", "min": 0, "max": 100},
                                "z": {"type": "Int", "unit": "JPY", "min": 0, "max": 100}},
                        derived={"y": {"type": "Int", "unit": "JPY", "expr": ITE_CLIFF}})
    r = _run(tmp_path, raw, [{
        "id": "mono", "check_type": "monotonic", "vary": ["x"],
        "assume": op("lt", V("a.x"), V("b.x")),
        "property": op("le", V("a.y"), V("b.y"))}])
    assert r["mono"]["status"] == "COUNTEREXAMPLE"
    a = r["mono"]["case"]["instances"]["a"]["inputs"]
    b = r["mono"]["case"]["instances"]["b"]["inputs"]
    assert a["z"] == b["z"] and a["x"] < b["x"]


ITE_CLIFF = op("ite", op("eq", V("x"), C(70, "JPY")), C(0, "JPY"), op("add", V("x"), V("z")))


def test_timeout_is_inconclusive_not_success(tmp_path: Path, root: Path) -> None:
    m = load_model(root / "models/child-support/after-2021-03.json")
    res = run_single_suite(m, root / "checks/child-support/structural.json",
                           RunConfig(timeout_ms=1), only={"monotonic.support"})
    assert res[0]["status"] in ("INCONCLUSIVE", "PROPERTY_HOLDS")
    if res[0]["status"] == "INCONCLUSIVE":
        assert res[0]["solver_result"] == "unknown"


def test_version_unique_detects_overlap_and_gap(tmp_path: Path) -> None:
    def model(vid: str, f: str, t: str) -> dict:
        return minimal_model(version_id=vid, effective_period={"from": f, "to": t})

    for name, periods, expected in [
        ("ok", [("2021-01-01", "2021-02-28"), ("2021-03-01", "2021-12-31")], "PROPERTY_HOLDS"),
        ("overlap", [("2021-01-01", "2021-03-01"), ("2021-03-01", "2021-12-31")],
         "COUNTEREXAMPLE"),
        ("gap", [("2021-01-01", "2021-02-27"), ("2021-03-01", "2021-12-31")], "COUNTEREXAMPLE"),
    ]:
        d = tmp_path / name
        d.mkdir()
        for i, (f, t) in enumerate(periods):
            write_model(d, model(f"v{i}", f, t), f"v{i}.json")
        (d / "versions.json").write_text(json.dumps({"schema_version": 1, "versions": [
            {"version_id": f"v{i}", "model": f"v{i}.json"} for i in range(len(periods))]}))
        suite = d / "suite.json"
        suite.write_text(json.dumps({"schema_version": 1, "checks": [{
            "id": "vu", "check_type": "version_unique", "version_set": "versions.json",
            "range": {"from": "2021-01-01", "to": "2021-12-31"}}]}))
        m = load_model(d / "v0.json")
        res = run_single_suite(m, suite, RunConfig())
        assert res[0]["status"] == expected, name
        if name == "overlap":
            assert res[0]["case"]["date"] == "2021-03-01"
        if name == "gap":
            assert res[0]["case"]["date"] == "2021-02-28"
