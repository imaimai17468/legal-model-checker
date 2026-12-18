from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]


def V(n: str) -> dict[str, Any]:
    return {"op": "var", "name": n}


def C(v: Any, unit: str | None = None, typ: str | None = None) -> dict[str, Any]:
    d: dict[str, Any] = {"op": "const", "value": v}
    if unit:
        d["unit"] = unit
    if typ:
        d["type"] = typ
    return d


def op(n: str, *a: Any, **k: Any) -> dict[str, Any]:
    return {"op": n, "args": list(a), **k}


def minimal_model(**overrides: Any) -> dict[str, Any]:
    m: dict[str, Any] = {
        "schema_version": 1, "model_id": "t", "version_id": "v", "kind": "synthetic",
        "sources": {"s": {"kind": "model_assumption", "review_status": "draft"}},
        "inputs": {"x": {"type": "Int", "unit": "JPY", "min": 0, "max": 100}},
        "constants": {"k": {"type": "Int", "unit": "JPY", "value": 10}},
        "derived": {"y": {"type": "Int", "unit": "JPY",
                          "expr": op("add", V("x"), V("k"))}},
        "layers": {"L": {"values": ["a", "b"]}},
        "rules": [
            {"id": "R.a", "layer": "L", "value": "a", "when": op("lt", V("x"), C(50, "JPY"))},
            {"id": "R.b", "layer": "L", "value": "b", "when": op("ge", V("x"), C(50, "JPY"))},
        ],
        "outputs": ["y", "L"],
    }
    m.update(overrides)
    return m


@pytest.fixture
def root() -> Path:
    return ROOT


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_model(tmp: Path, raw: dict[str, Any], name: str = "m.json") -> Path:
    p = tmp / name
    p.write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")
    return p


def clone(x: Any) -> Any:
    return copy.deepcopy(x)
