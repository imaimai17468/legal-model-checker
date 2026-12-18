"""Run the mutation analysis and write reports/mutation/summary.json (mutants are synthetic)."""

from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.mutation.mutants import analyse  # noqa: E402


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="lmc-mutation-") as d:
        report = analyse(Path(d))
    out = ROOT / "reports/mutation/summary.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    report["note"] = ("Mutated models are deliberately wrong. These results describe the "
                      "sensitivity of the check suites, not findings about the statute.")
    out.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    for name, r in report["mutants"].items():
        print(f"{'DETECTED' if r['detected'] else 'SURVIVED'} {name}: {r['description']}")
        for cid, st in r["detected_by"].items():
            print(f"    {cid}: {st['baseline']} -> {st['mutant']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
