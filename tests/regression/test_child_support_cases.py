"""Regression cases for the child-support models.

Expected values come from (a) the official guidance (こども家庭庁 Q&A / leaflet), marked
"official", or (b) a hand calculation from the pinned statutory text, marked "derived" — the
latter is a secondary interpretation documented next to each case.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from lmc.evaluator.concrete import evaluate
from lmc.model.loader import load_model

ROOT = Path(__file__).resolve().parents[2]
BEFORE = load_model(ROOT / "models/child-support/before-2021-03.json")
AFTER = load_model(ROOT / "models/child-support/after-2021-03.json")
BASE: dict[str, Any] = json.loads(
    (ROOT / "examples/child-support/case-dbp-mother.json").read_text())["inputs"]


def run(model: Any, **changes: Any) -> dict[str, Any]:
    inputs = {**BASE, **changes}
    if "dbp_right_date" not in model.inputs:
        inputs.pop("dbp_right_date", None)
    res = evaluate(model, inputs)
    assert res.ok, res.input_errors
    assert res.domain_ok, res.domain_violations
    assert not res.diagnostics, res.diagnostics
    return res.values


def test_official_dbp_difference_paid_after_amendment() -> None:
    # official: Q&A Q1 「子の加算部分の月額が…低い場合には、差額分を…受給できる」
    after = run(AFTER)
    assert after["pension_compared_monthly"] == 18740  # derived: floor(224,900/12)=18,741 -> 18,740
    assert after["monthly_amount"] == 43160 - 18740
    # official: Q&A Q1 「これまでは…児童扶養手当は支給されませんでした」
    before = run(BEFORE)
    assert before["pension_compared_monthly"] == 83880  # derived: floor(1,006,600/12) -> 83,880
    assert before["monthly_amount"] == 0


def test_grade1_same_child_addition() -> None:
    assert run(AFTER, dbp_grade="grade1")["monthly_amount"] == 24420
    before = run(BEFORE, dbp_grade="grade1")
    assert before["pension_compared_monthly"] == 100170  # floor(1,202,025/12)=100,168 -> 100,170
    assert before["monthly_amount"] == 0


def test_no_child_addition_means_no_reduction_after() -> None:
    after = run(AFTER, child_maintained_by_claimant=False)
    assert after["pension_compared_monthly"] == 0
    assert after["monthly_amount"] == 43160
    assert run(BEFORE, child_maintained_by_claimant=False)["monthly_amount"] == 0


@pytest.mark.parametrize("income_amount, expected", [
    (489999, 43160),   # derived: below 全部支給限度 (0 dependents: 490,000)
    (490000, 43150),   # derived: at the limit the stop amount is 0*rate + 10
    (1919999, 10180),  # derived: the smallest partial amount
    (1920000, 0),      # derived: 全部停止
])
def test_income_boundaries_without_pension(income_amount: int, expected: int) -> None:
    # income_amount = total - 80,000 (no dependents, no deductions)
    values = run(AFTER, dbp_receivable=False, nontaxable_pension_misc_income_2019=0,
                 n_dependents=0, claimant_total_income_2019=income_amount + 80000)
    assert values["income_amount"] == income_amount
    assert values["monthly_amount"] == expected


def test_nontaxable_pension_counts_only_after() -> None:
    after = run(AFTER, claimant_total_income_2019=1500000, nontaxable_pension_misc_income_2019=303600)
    before = run(BEFORE, claimant_total_income_2019=1500000,
                 nontaxable_pension_misc_income_2019=303600)
    assert after["income_amount"] == before["income_amount"] + 303600


@pytest.mark.parametrize("birth, eligible_in_march_2021", [
    ((2002, 4, 1), False),  # 18歳到達 2020-03-31 → 令和元年度末で終了
    ((2002, 4, 2), True),   # 18歳到達 2020-04-01 → 令和2年度末まで
])
def test_age_boundary_april_first(birth: tuple[int, int, int], eligible_in_march_2021: bool) -> None:
    y, m, d = birth
    v = run(AFTER, child_birth_year=y, child_birth_month=m, child_birth_day=d,
            child_maintained_by_claimant=False)
    assert (v["eligibility"] == "eligible") is eligible_in_march_2021


@pytest.mark.parametrize("claim, start", [
    (20210630, 202103),  # official: Q&A Q4 6月30日までの申請で3月分から
    (20210701, 202108),  # official: Q&A Q4 期間経過後は申請月の翌月分から
    (20210215, 202103),  # derived: 施行日前の請求には附則を適用しない（仮定 A-5）; 本則で翌月
])
def test_transition_start_month(claim: int, start: int) -> None:
    assert run(AFTER, claim_date=claim)["start_month"] == start


def test_transition_new_eligible_on_march_first() -> None:
    # official: Q&A p.3 「令和３年３月１日に新たに支給要件に該当した方は…令和３年４月分の手当から」
    v = run(AFTER, eligibility_start_date=20210301, claim_date=20210420)
    assert v["start_month"] == 202104


def test_ineligible_examples() -> None:
    assert run(AFTER, child_in_foster_care=True)["eligibility"] == "ineligible"
    assert run(AFTER, claimant_role="father",
               claimant_shares_livelihood_with_child=False)["eligibility"] == "ineligible"
    assert run(AFTER, child_shares_livelihood_with_other_parent=True)["eligibility"] == "ineligible"
    assert run(AFTER, child_shares_livelihood_with_other_parent=True, other_parent_disabled=True,
               child_reason="other_parent_disabled")["eligibility"] == "eligible"


@pytest.mark.parametrize("changes, expected", [
    # derived: 53,350 − round10(18,741 + min(18,741, 5,000)) = 53,350 − 23,740
    ({"n_children": 2, "child2_maintained_by_claimant": True}, 29610),
    # derived: 2人目に子の加算がない → 第一順位児童は0円、第二順位児童 18,741 → 上限 5,000
    ({"n_children": 2, "child2_maintained_by_claimant": False}, 48350),
    # derived: 3人目の加算 75,000円（月額 6,250）が最も低い → 6,250 + 5,000 + 3,000 = 14,250
    ({"n_children": 3, "child2_maintained_by_claimant": True, "child3_maintained_by_claimant": True}, 45210),
])
def test_multiple_children_after(changes: dict[str, Any], expected: int) -> None:
    assert run(AFTER, **changes)["monthly_amount"] == expected


def test_multiple_children_before_still_stopped() -> None:
    # 改正前は子の加算を含む年金全体と比べるため、子が増えても全部停止のまま
    assert run(BEFORE, n_children=3, child2_maintained_by_claimant=True,
               child3_maintained_by_claimant=True)["monthly_amount"] == 0


def test_generated_models_are_up_to_date() -> None:
    r = subprocess.run([sys.executable, str(ROOT / "tools/build_child_support_models.py"),
                        "--check"], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr
