from __future__ import annotations

from pathlib import Path

import pytest

from tests.mutation.mutants import analyse

# Mutants that must be detected by at least one independent check.
# "pension-round-floor" is an equivalent mutant in the MVP domain (18,741 rounds to 18,740 either
# way) and "father-livelihood" is only detected indirectly; both are reported, not required.
MUST_DETECT = {
    "rate", "full-boundary", "stop-limit", "adjust-whole-pension", "drop-foster-override",
    "deadline", "transition-month", "no-income-inclusion", "eligibility-gap", "income-for-all",
}


@pytest.mark.slow
def test_mutants_are_detected(tmp_path: Path) -> None:
    report = analyse(tmp_path)
    missed = [n for n in MUST_DETECT if not report["mutants"][n]["detected"]]
    assert not missed, {n: report["mutants"][n] for n in missed}
