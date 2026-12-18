from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

ROOT = Path(__file__).resolve().parents[2]


def _schema(name: str) -> dict:
    return json.loads((ROOT / f"schemas/{name}.schema.json").read_text())


@pytest.mark.parametrize("path", sorted(
    str(p.relative_to(ROOT)) for p in (ROOT / "models").rglob("*.json")
    if p.name != "versions.json"))
def test_models_match_schema(path: str) -> None:
    jsonschema.validate(json.loads((ROOT / path).read_text()), _schema("model"))


@pytest.mark.parametrize("path", sorted(
    str(p.relative_to(ROOT)) for p in (ROOT / "checks").rglob("*.json")))
def test_suites_match_schema(path: str) -> None:
    jsonschema.validate(json.loads((ROOT / path).read_text()), _schema("check"))


@pytest.mark.parametrize("path", sorted(
    str(p.relative_to(ROOT)) for p in (ROOT / "reports/golden").glob("*.json")))
def test_golden_results_match_schema(path: str) -> None:
    jsonschema.validate(json.loads((ROOT / path).read_text()), _schema("result"))
