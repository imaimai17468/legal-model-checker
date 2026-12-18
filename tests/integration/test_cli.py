from __future__ import annotations

import json
from pathlib import Path

import pytest

from lmc.cli import main

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture(autouse=True)
def _cwd(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)


def test_validate_with_quotes() -> None:
    assert main(["validate", "--check-quotes", "models/pension/dbp-fy2020.json",
                 "models/child-support/before-2021-03.json",
                 "models/child-support/after-2021-03.json",
                 "models/child-support/counterfactual-adjustment-only.json"]) == 0


def test_sources_manifest_matches() -> None:
    assert main(["sources"]) == 0


def test_eval_json(capsys: pytest.CaptureFixture[str]) -> None:
    assert main(["eval", "models/child-support/after-2021-03.json", "--input",
                 "examples/child-support/case-dbp-mother.json", "--format", "json"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["outputs"]["monthly_amount"] == 24420
    assert out["domain_ok"] is True


@pytest.mark.parametrize("model, suite", [
    ("models/synthetic/benefit-adjustment.json", "checks/synthetic/benefit-adjustment.json"),
    ("models/synthetic/progressive-tax.json", "checks/synthetic/progressive-tax.json"),
    ("models/child-support/before-2021-03.json", "checks/child-support/structural.json"),
    ("models/child-support/after-2021-03.json", "checks/child-support/structural.json"),
    ("models/child-support/after-2021-03.json", "checks/child-support/temporal.json"),
    ("models/child-support/before-2021-03.json", "checks/child-support/multi-child.json"),
    ("models/child-support/after-2021-03.json", "checks/child-support/multi-child.json"),
])
def test_check_suites_meet_expectations(model: str, suite: str, tmp_path: Path) -> None:
    out = tmp_path / "r.json"
    assert main(["check", model, "--suite", suite, "--ci", "--format", "json",
                 "--output", str(out), "--smt2-dir", str(tmp_path / "smt2")]) == 0
    results = json.loads(out.read_text())["results"]
    assert all(r.get("expectation_met", True) for r in results)
    assert list((tmp_path / "smt2").glob("*.smt2"))
    assert main(["replay", str(out)]) == 0


def test_diff_suite_and_replay(tmp_path: Path) -> None:
    out = tmp_path / "diff.json"
    assert main(["diff", "models/child-support/before-2021-03.json",
                 "models/child-support/after-2021-03.json",
                 "--suite", "checks/child-support/amendment.json", "--ci", "--format", "json",
                 "--output", str(out)]) == 0
    assert main(["replay", "--strict", str(out)]) == 0


def test_replay_detects_tampering(tmp_path: Path) -> None:
    out = tmp_path / "diff.json"
    main(["diff", "models/child-support/before-2021-03.json",
          "models/child-support/after-2021-03.json", "--suite",
          "checks/child-support/amendment.json", "--only", "amendment.new-eligible",
          "--format", "json", "--output", str(out)])
    data = json.loads(out.read_text())
    inst = data["results"][0]["case"]["instances"]["new"]
    for step in inst["trace"]:
        if step["name"] == "monthly_amount":
            step["value"] += 1
    out.write_text(json.dumps(data))
    assert main(["replay", str(out)]) == 4


def test_ci_flag_fails_on_unmet_expectation(tmp_path: Path) -> None:
    suite = tmp_path / "s.json"
    suite.write_text(json.dumps({"schema_version": 1, "checks": [{
        "id": "x", "check_type": "domain_nonempty", "expect": "NO_WITNESS"}]}))
    model = "models/synthetic/benefit-adjustment.json"
    assert main(["check", model, "--suite", str(suite)]) == 0
    assert main(["check", model, "--suite", str(suite), "--ci"]) == 1


def test_invalid_model_exit_code(tmp_path: Path) -> None:
    p = tmp_path / "bad.json"
    p.write_text(json.dumps({"schema_version": 1, "model_id": "x", "version_id": "y",
                             "derived": {"a": {"type": "Int", "expr": {"op": "nope"}}}}))
    assert main(["validate", str(p)]) == 2
