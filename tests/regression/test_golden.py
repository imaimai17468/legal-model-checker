from __future__ import annotations

from pathlib import Path

import pytest

from lmc.cli import main

ROOT = Path(__file__).resolve().parents[2]


def test_golden_results_replay(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(ROOT)
    files = sorted(str(p.relative_to(ROOT)) for p in (ROOT / "reports/golden").glob("*.json"))
    assert files
    assert main(["replay", "--strict", *files]) == 0
