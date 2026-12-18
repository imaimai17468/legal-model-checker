"""Generate the child-support / disability basic pension models (JSON) from shared parts.

The JSON files under ``models/`` are the canonical artifacts consumed by ``lmc``.  This script
only exists so that the shared parts of the three child-support variants are written once.
``tests/regression/test_models_generated.py`` checks that the committed JSON equals the output
of this script.

Every constant, derived value, rule and non-formal input cites a source entry.  Source entries
for statutory text carry a verbatim quote; ``lmc validate --check-quotes`` verifies that each
quote occurs in the pinned e-Gov XML file whose SHA-256 is recorded in ``sources/manifest.json``.

Usage:  uv run python tools/build_child_support_models.py [--check]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = json.loads((ROOT / "sources" / "manifest.json").read_text(encoding="utf-8"))

JPY_Y = "JPY/year"
JPY_M = "JPY/month"
YM = "YYYYMM"
YMD = "YYYYMMDD"


# --- expression helpers ------------------------------------------------------------------------

def V(name: str) -> dict[str, Any]:
    return {"op": "var", "name": name}


def C(value: Any, unit: str | None = None, typ: str | None = None) -> dict[str, Any]:
    out: dict[str, Any] = {"op": "const", "value": value}
    if unit is not None:
        out["unit"] = unit
    if typ is not None:
        out["type"] = typ
    return out


def E(value: str) -> dict[str, Any]:
    return {"op": "const", "value": value}


def op(name: str, *args: Any, **kw: Any) -> dict[str, Any]:
    return {"op": name, "args": list(args), **kw}


def AND(*a: Any) -> dict[str, Any]:
    return op("and", *a)


def OR(*a: Any) -> dict[str, Any]:
    return op("or", *a)


def NOT(a: Any) -> dict[str, Any]:
    return op("not", a)


def EQ(a: Any, b: Any) -> dict[str, Any]:
    return op("eq", a, b)


def ITE(c: Any, t: Any, e: Any) -> dict[str, Any]:
    return op("ite", c, t, e)


def ROUND(x: Any, step: int, mode: str) -> dict[str, Any]:
    return {"op": "round", "mode": mode, "step": step, "args": [x]}


def is_(layer: str, value: str) -> dict[str, Any]:
    return EQ(V(layer), E(value))


def next_month(ym: Any) -> dict[str, Any]:
    return ITE(EQ(op("mod", ym, C(100, YM)), C(12, YM)),
               op("add", ym, C(89, YM)), op("add", ym, C(1, YM)))


# --- sources -----------------------------------------------------------------------------------

def manifest_entry(snapshot: str, law_id: str) -> dict[str, Any]:
    for e in MANIFEST["snapshots"][snapshot]["laws"]:
        if e["law_id"] == law_id:
            return e
    raise KeyError((snapshot, law_id))


def statute(snapshot: str, law_id: str, location: str, quote: str | list[str],
            interpretation: str, review: str = "source_checked",
            kind: str = "statute") -> dict[str, Any]:
    e = manifest_entry(snapshot, law_id)
    return {
        "kind": kind,
        "law_id": law_id,
        "law_title": e["law_title"],
        "revision_id": e["law_revision_id"],
        "effective_from": e["amendment_enforcement_date"],
        "retrieved_at": e["retrieved_at"],
        "location": location,
        "quote": quote,
        "url": e["url"],
        "file": e["path"],
        "sha256": e["sha256"],
        "interpretation": interpretation,
        "review_status": review,
    }


ACT = "336AC0000000238"
ORDER = "336CO0000000405"
NPA = "334AC0000000141"
KAITEI = "417CO0000000092"

OFFICIAL_MHLW_2020 = {
    "kind": "official_guidance",
    "title": "厚生労働省 第51回社会保障審議会年金事業管理部会 資料「障害年金の業務統計等について」"
             "（2020-09-10）参考資料「障害年金制度の概要」",
    "url": "https://www.mhlw.go.jp/content/12508000/000669908.pdf",
    "location": "PDF p.19（印刷頁18）",
    "quote": ["障害基礎年金（２級）781,700円", "子の加算（第１・２子）各 224,900円",
              "（金額は令和２年４月現在の年額）"],
    "sha256": "9868ca653dec636823a395586a522e91a8d3418543e7d547cecef7832dae8880",
    "retrieved_at": "2026-12-18",
    "interpretation": "令和2年度の障害基礎年金額と子の加算額の公式値。法令から導出した額との照合に用いる"
                      "（独立した検算であり、法令本文の代替ではない）。",
    "review_status": "source_checked",
}
OFFICIAL_MHLW_PRESS_2020 = {
    "kind": "official_guidance",
    "title": "厚生労働省 報道発表「令和2年度の年金額改定について」（2020-01-24）",
    "url": "https://www.mhlw.go.jp/content/12502000/000588114.pdf",
    "location": "p.2",
    "quote": "新規裁定年金・既裁定年金ともに名目手取り賃金変動率（0.3％）を用います。",
    "note": "原URLは取得時点（2026-12-18）で404。Internet Archive に保存された同URLのPDFで確認した（SHA-256は保存物のもの）。",
    "sha256": "b8a232c43d350ba3f8f449f39788f42e72c8d5d3912f72344722c18ffb0581d9",
    "retrieved_at": "2026-12-18",
    "interpretation": "令和2年度は新規裁定者・既裁定者とも同じ改定率であり、国民年金法第33条の2の"
                      "「第27条の3及び第27条の5の規定の適用がないものとして改定した改定率」も1.001と"
                      "解した。公式資料にこの率の数値の明記はなく、推論である。上記の公式額"
                      "（224,900円）との一致で検算した。",
    "review_status": "interpretation_review_needed",
}
OFFICIAL_CFA_QA = {
    "kind": "official_guidance",
    "title": "こども家庭庁 児童扶養手当法の一部改正に関するQ&A（障害基礎年金等との併給調整）",
    "url": "https://www.cfa.go.jp/sites/default/files/node/basic_page/field_ref_resources/"
           "71de338f-5ed2-4c95-9848-3fd387d0b4d7/82eec366/"
           "20230401_policies_hitori-oya_fuyou-teate_03.pdf",
    "location": "p.1 Q1, p.2 Q2-Q4, p.3",
    "quote": ["障害基礎年金等の子の加算部分の月額が児童扶養手当の月額（43,160円（全額支給の場合））より"
              "低い場合には、差額分を児童扶養手当として受給できるようになります。",
              "令和３年６月30日までに申請手続きをすれば、令和３年３月分までさかのぼって手当の受給が"
              "可能になる"],
    "sha256": "03dcc74d035be2f7d6e963e06f1ff954c8757b2b16f3c3f8c68e4558f9132262",
    "retrieved_at": "2026-12-18",
    "interpretation": "改正効果・経過措置の独立した確認とテスト期待値に用いる。",
    "review_status": "source_checked",
}


def model_assumption(text: str) -> dict[str, Any]:
    return {"kind": "model_assumption", "title": text, "interpretation": text,
            "review_status": "interpretation_review_needed"}


# --- pension model -----------------------------------------------------------------------------

def child_fields(i: int) -> tuple[str, str, str]:
    """Input names of the birth date of the i-th child (child 1 keeps the original names)."""
    base = "child" if i == 1 else f"child{i}"
    return f"{base}_birth_year", f"{base}_birth_month", f"{base}_birth_day"


def birth_fy_reach18(prefix: str = "", i: int = 1) -> dict[str, Any]:
    y, m, d = child_fields(i)
    by, bm, bd = V(prefix + y), V(prefix + m), V(prefix + d)
    early = OR(op("lt", bm, C(4)), AND(EQ(bm, C(4)), EQ(bd, C(1))))
    return op("sub", op("add", by, C(18)), ITE(early, C(1), C(0)))


def fiscal_year_of_month(ym: Any) -> dict[str, Any]:
    year = op("div", ym, C(100))
    return op("sub", year, ITE(op("lt", op("mod", ym, C(100)), C(4)), C(1), C(0)))


def under20_at_month_start(ym: Any, prefix: str = "", i: int = 1) -> dict[str, Any]:
    # 二十歳に達する日（誕生日の前日）より前 ⇔ 月初日の翌日 < 20回目の誕生日
    y, m, d = child_fields(i)
    by, bm, bd = V(prefix + y), V(prefix + m), V(prefix + d)
    birthday20 = op("add", op("mul", C(10000), op("add", by, C(20))), op("mul", C(100), bm), bd)
    month_day2 = op("add", op("mul", C(100), op("reunit", ym, to="1",
                                                  reason="YYYYMM を日付整数比較に用いるため単位を外す")),
                    C(2))
    return op("lt", month_day2, birthday20)


def valid_date_parts(y: str, m: str, d: str) -> dict[str, Any]:
    yv, mv, dv = V(y), V(m), V(d)
    leap = AND(EQ(op("mod", yv, C(4)), C(0)),
               OR(op("neq", op("mod", yv, C(100)), C(0)), EQ(op("mod", yv, C(400)), C(0))))
    dim = ITE(EQ(mv, C(2)), ITE(leap, C(29), C(28)),
              ITE(OR(EQ(mv, C(4)), EQ(mv, C(6)), EQ(mv, C(9)), EQ(mv, C(11))), C(30), C(31)))
    return AND(op("ge", mv, C(1)), op("le", mv, C(12)), op("ge", dv, C(1)), op("le", dv, dim))


def valid_date_int(name: str) -> dict[str, Any]:
    x = V(name)
    y = op("div", x, C(10000, YMD))
    m = op("mod", op("div", x, C(100, YMD)), C(100, YMD))
    d = op("mod", x, C(100, YMD))
    yv, mv, dv = (op("reunit", e, to="1", reason="日付整数の年・月・日成分") for e in (y, m, d))
    leap = AND(EQ(op("mod", yv, C(4)), C(0)),
               OR(op("neq", op("mod", yv, C(100)), C(0)), EQ(op("mod", yv, C(400)), C(0))))
    dim = ITE(EQ(mv, C(2)), ITE(leap, C(29), C(28)),
              ITE(OR(EQ(mv, C(4)), EQ(mv, C(6)), EQ(mv, C(9)), EQ(mv, C(11))), C(30), C(31)))
    return AND(op("ge", mv, C(1)), op("le", mv, C(12)), op("ge", dv, C(1)), op("le", dv, dim))


def pension_model() -> dict[str, Any]:
    snap = "after-2021-03"  # 国民年金法の該当する条文は改正前後で同一（manifest 参照）
    S = {
        "npa-33-1": statute(snap, NPA, "国民年金法第33条第1項",
                            "障害基礎年金の額は、七十八万九百円に改定率を乗じて得た額（その額に五十円未満の端数が"
                            "生じたときは、これを切り捨て、五十円以上百円未満の端数が生じたときは、これを百円に"
                            "切り上げるものとする。）とする。",
                            "2級の年額。端数処理は50円未満切り捨て・50円以上100円未満は100円に切り上げ。"),
        "npa-33-2": statute(snap, NPA, "国民年金法第33条第2項",
                            "障害の程度が障害等級の一級に該当する者に支給する障害基礎年金の額は、前項の規定に"
                            "かかわらず、同項に定める額の百分の百二十五に相当する額とする。",
                            "1級は2級の額の125/100。"),
        "npa-17": statute(snap, NPA, "国民年金法第17条第1項",
                          "年金給付の額に五十銭未満の端数が生じたときは、これを切り捨て、五十銭以上一円未満の端数"
                          "が生じたときは、これを一円に切り上げるものとする。",
                          "1級の額（125/100）に生じる1円未満の端数処理。"),
        "npa-33-2-1": statute(snap, NPA, "国民年金法第33条の2第1項",
                              "受給権者によつて生計を維持しているその者の子（十八歳に達する日以後の最初の三月三十一日"
                              "までの間にある子及び二十歳未満であつて障害等級に該当する障害の状態にある子に限る。）が"
                              "あるときは、前条の規定にかかわらず、同条に定める額にその子一人につきそれぞれ七万四千九百円"
                              "に改定率（第二十七条の三及び第二十七条の五の規定の適用がないものとして改定した改定率とする。"
                              "以下この項において同じ。）を乗じて得た額（そのうち二人までについては、それぞれ二十二万四千"
                              "七百円に改定率を乗じて得た額とし、それらの額に五十円未満の端数が生じたときは、これを切り"
                              "捨て、五十円以上百円未満の端数が生じたときは、これを百円に切り上げるものとする。）を加算"
                              "した額とする。",
                              "子の加算。2人までは224,700円×改定率、3人目以降は74,900円×改定率（子の加算用の改定率）。"
                              "生計維持は外部の認定済み事実。",
                              review="interpretation_review_needed"),
        "kaitei-r2": statute(snap, KAITEI, "国民年金法による改定率の改定等に関する政令 第1条",
                             "令和二年度における国民年金法第二十七条に規定する改定率は、一・〇〇一とする。",
                             "令和2年度の改定率。", kind="regulation"),
        "mhlw-2020-amounts": OFFICIAL_MHLW_2020,
        "mhlw-2020-press": OFFICIAL_MHLW_PRESS_2020,
        "asm-age": model_assumption(
            "年齢到達日は誕生日の前日とする（年齢計算ニ関スル法律・民法第143条の一般的な解釈）。"
            "対象月の判定は月の初日時点で行う。"),
        "asm-external": model_assumption(
            "障害等級認定、受給権の有無、支給停止の有無、生計維持は外部の認定済み事実として入力する。"),
        "asm-addition-order": model_assumption(
            "第33条の2第1項は2人までの子に224,700円×改定率を加算すると定めるが、どの子に当てるかは定めない。"
            "番号の小さい加算対象の子から割り当てる。子ごとの額の多重集合は割り当て方によらない。"),
    }
    inputs = {
        "judgment_month": {"type": "Int", "unit": YM, "min": 202004, "max": 202103,
                           "description": "年金額を判定する月（令和2年度に限る）",
                           "origin": "formal"},
        "receivable": {"type": "Bool", "origin": "external_fact", "sources": ["asm-external"],
                       "description": "障害基礎年金の受給権を有する"},
        "fully_suspended": {"type": "Bool", "origin": "external_fact", "sources": ["asm-external"],
                            "description": "その全額につき支給が停止されている"},
        "partially_suspended": {"type": "Bool", "origin": "external_fact",
                                "sources": ["asm-external"],
                                "description": "一部支給停止（第36条の3等）がある（MVP対象外）"},
        "grade": {"type": "Enum", "values": ["grade1", "grade2"], "origin": "external_fact",
                  "sources": ["asm-external"], "description": "障害等級"},
        "child_maintained": {"type": "Bool", "origin": "external_fact", "sources": ["asm-external"],
                             "description": "受給権者によって生計を維持している子である"},
        "child_birth_year": {"type": "Int", "min": 1990, "max": 2021},
        "child_birth_month": {"type": "Int", "min": 1, "max": 12},
        "child_birth_day": {"type": "Int", "min": 1, "max": 31},
        "child_disability_grade": {"type": "Bool", "origin": "external_fact",
                                   "sources": ["asm-external"],
                                   "description": "子が障害等級（1級・2級）に該当する障害の状態にある"},
    }
    for i in (2, 3):
        y, m, d = child_fields(i)
        inputs[f"child{i}_present"] = {"type": "Bool", "origin": "external_fact",
                                       "sources": ["asm-external"],
                                       "description": f"{i}人目の子がいる"}
        inputs[f"child{i}_maintained"] = {"type": "Bool", "origin": "external_fact",
                                          "sources": ["asm-external"],
                                          "description": f"{i}人目の子が受給権者によって生計を維持されている"}
        inputs[y] = {"type": "Int", "min": 1990, "max": 2021}
        inputs[m] = {"type": "Int", "min": 1, "max": 12}
        inputs[d] = {"type": "Int", "min": 1, "max": 31}
        inputs[f"child{i}_disability_grade"] = {"type": "Bool", "origin": "external_fact",
                                                "sources": ["asm-external"],
                                                "description": f"{i}人目の子が障害等級に該当する障害の状態にある"}
    constants = {
        "base_amount_statute": {"type": "Int", "unit": JPY_Y, "value": 780900,
                                "sources": ["npa-33-1"]},
        "child_addition_statute": {"type": "Int", "unit": JPY_Y, "value": 224700,
                                   "sources": ["npa-33-2-1"]},
        "child_addition_third_statute": {"type": "Int", "unit": JPY_Y, "value": 74900,
                                         "sources": ["npa-33-2-1"],
                                         "description": "3人目以降の子の加算（改定率を乗じる前）"},
        "kaitei_ritsu": {"type": "Rational", "value": "1.001", "sources": ["kaitei-r2"]},
        "kaitei_ritsu_child": {"type": "Rational", "value": "1.001",
                               "sources": ["kaitei-r2", "mhlw-2020-press", "mhlw-2020-amounts"],
                               "description": "子の加算用の改定率。数値の明記がなく推論（open-issues参照）。"},
        "grade1_ratio": {"type": "Rational", "value": "1.25", "sources": ["npa-33-2"]},
    }
    derived = {
        "basic_grade2_annual": {
            "type": "Int", "unit": JPY_Y, "sources": ["npa-33-1", "kaitei-r2"],
            "expr": ROUND(op("mul", V("base_amount_statute"), V("kaitei_ritsu")), 100, "half_up")},
        "basic_annual": {
            "type": "Int", "unit": JPY_Y, "sources": ["npa-33-2", "npa-17"],
            "expr": ITE(EQ(V("grade"), E("grade1")),
                        ROUND(op("mul", V("basic_grade2_annual"), V("grade1_ratio")), 1, "half_up"),
                        V("basic_grade2_annual"))},
        "child_fy_reach18": {"type": "Int", "sources": ["npa-33-2-1", "asm-age"],
                             "expr": birth_fy_reach18()},
        "judgment_fy": {"type": "Int", "sources": ["asm-age"],
                        "expr": fiscal_year_of_month(op("reunit", V("judgment_month"), to="1",
                                                          reason="YYYYMM から年度を算出"))},
        "child_within_18_fy": {"type": "Bool", "sources": ["npa-33-2-1", "asm-age"],
                               "expr": op("le", V("judgment_fy"), V("child_fy_reach18"))},
        "child_under_20": {"type": "Bool", "sources": ["npa-33-2-1", "asm-age"],
                           "expr": under20_at_month_start(V("judgment_month"))},
        "addition_for_child": {
            "type": "Bool", "sources": ["npa-33-2-1"],
            "expr": AND(V("receivable"), V("child_maintained"),
                        OR(V("child_within_18_fy"),
                           AND(V("child_under_20"), V("child_disability_grade"))))},
        "addition_amount_first_two": {
            "type": "Int", "unit": JPY_Y, "sources": ["npa-33-2-1", "kaitei-r2"],
            "expr": ROUND(op("mul", V("child_addition_statute"), V("kaitei_ritsu_child")), 100,
                          "half_up")},
        "addition_amount_third": {
            "type": "Int", "unit": JPY_Y, "sources": ["npa-33-2-1", "kaitei-r2"],
            "expr": ROUND(op("mul", V("child_addition_third_statute"), V("kaitei_ritsu_child")), 100,
                          "half_up")},
    }
    for i in (2, 3):
        derived[f"child{i}_fy_reach18"] = {"type": "Int", "sources": ["npa-33-2-1", "asm-age"],
                                           "expr": birth_fy_reach18(i=i)}
        derived[f"child{i}_within_18_fy"] = {
            "type": "Bool", "sources": ["npa-33-2-1", "asm-age"],
            "expr": op("le", V("judgment_fy"), V(f"child{i}_fy_reach18"))}
        derived[f"child{i}_under_20"] = {"type": "Bool", "sources": ["npa-33-2-1", "asm-age"],
                                         "expr": under20_at_month_start(V("judgment_month"), i=i)}
        derived[f"addition_for_child{i}"] = {
            "type": "Bool", "sources": ["npa-33-2-1"],
            "expr": AND(V("receivable"), V(f"child{i}_present"), V(f"child{i}_maintained"),
                        OR(V(f"child{i}_within_18_fy"),
                           AND(V(f"child{i}_under_20"), V(f"child{i}_disability_grade"))))}
    # そのうち二人までは224,700円×改定率、3人目以降は74,900円×改定率。加算対象の子に番号順で割り当てる
    # （どの子に割り当てても額の多重集合は同じ。asm-addition-order）。
    derived.update({
        "child1_addition_annual": {
            "type": "Int", "unit": JPY_Y, "sources": ["npa-33-2-1"],
            "expr": ITE(V("addition_for_child"), V("addition_amount_first_two"), C(0, JPY_Y))},
        "child2_addition_annual": {
            "type": "Int", "unit": JPY_Y, "sources": ["npa-33-2-1"],
            "expr": ITE(V("addition_for_child2"), V("addition_amount_first_two"), C(0, JPY_Y))},
        "child3_addition_annual": {
            "type": "Int", "unit": JPY_Y, "sources": ["npa-33-2-1", "asm-addition-order"],
            "expr": ITE(V("addition_for_child3"),
                        ITE(AND(V("addition_for_child"), V("addition_for_child2")),
                            V("addition_amount_third"), V("addition_amount_first_two")),
                        C(0, JPY_Y))},
        "child_addition_annual": {
            "type": "Int", "unit": JPY_Y, "sources": ["npa-33-2-1"],
            "description": "子の加算の合計（年額）",
            "expr": op("add", V("child1_addition_annual"), V("child2_addition_annual"),
                       V("child3_addition_annual"))},
        "total_annual": {"type": "Int", "unit": JPY_Y, "sources": ["npa-33-2-1"],
                         "expr": op("add", V("basic_annual"), V("child_addition_annual"))},
    })
    derived.update({
        "can_receive": {"type": "Bool", "sources": ["asm-external"],
                        "expr": AND(V("receivable"), NOT(V("fully_suspended")))},
    })
    return {
        "schema_version": 1,
        "model_id": "national-pension-disability-basic",
        "version_id": "fy2020",
        "kind": "statute",
        "description": "国民年金法 障害基礎年金の年額と子の加算（令和2年度、子3人まで）。"
                       "児童扶養手当モデルから import される。",
        "effective_period": {"from": "2020-04-01", "to": "2021-03-31"},
        "judgment_input": "judgment_month",
        "sources": S,
        "inputs": inputs,
        "constants": constants,
        "domain_constraints": [
            {"id": "dc.valid-birth-date", "reason": "暦上存在する生年月日に限る",
             "sources": ["asm-age"],
             "expr": valid_date_parts("child_birth_year", "child_birth_month", "child_birth_day")},
            {"id": "dc.no-partial-suspension", "reason": "一部支給停止（第36条の3等）はMVP対象外",
             "sources": ["asm-external"], "expr": NOT(V("partially_suspended"))},
            {"id": "dc.valid-birth-date-2", "reason": "暦上存在する生年月日に限る", "sources": ["asm-age"],
             "expr": valid_date_parts(*child_fields(2))},
            {"id": "dc.valid-birth-date-3", "reason": "暦上存在する生年月日に限る", "sources": ["asm-age"],
             "expr": valid_date_parts(*child_fields(3))},
            {"id": "dc.child3-needs-child2", "reason": "3人目の子がいるときは2人目の子もいる（入力の正規化）",
             "sources": ["asm-external"],
             "expr": op("implies", V("child3_present"), V("child2_present"))},
        ],
        "derived": derived,
        "outputs": ["basic_annual", "child_addition_annual", "total_annual", "can_receive",
                    "addition_for_child", "child1_addition_annual", "child2_addition_annual",
                    "child3_addition_annual"],
        "assumptions": [
            {"id": "A-pension-1", "text": "子は3人まで。224,700円×改定率の加算を、加算対象の子に番号順で2人まで割り当てる。",
             "sources": ["npa-33-2-1", "asm-addition-order"]},
            {"id": "A-pension-2", "text": "子の加算用の改定率を1.001とする（数値の公式明記なし）。",
             "sources": ["mhlw-2020-press"]},
        ],
        "unsupported_cases": [
            {"id": "U-pension-1", "text": "4人以上の子", "excluded_by": None},
            {"id": "U-pension-2", "text": "一部支給停止（20歳前障害の所得制限等）",
             "excluded_by": "dc.no-partial-suspension"},
        ],
    }


# --- child support models ----------------------------------------------------------------------

def child_support_model(variant: str) -> dict[str, Any]:
    """variant: 'before', 'after' or 'counterfactual' (after's adjustment, before's income rule)."""
    after_adjust = variant in ("after", "counterfactual")
    income_includes_nontaxable = variant == "after"
    snap = "before-2021-03" if variant == "before" else "after-2021-03"
    S: dict[str, Any] = {
        "act-3-1": statute(snap, ACT, "児童扶養手当法第3条第1項",
                           "この法律において「児童」とは、十八歳に達する日以後の最初の三月三十一日までの間にある者"
                           "又は二十歳未満で政令で定める程度の障害の状態にある者をいう。",
                           "児童の定義。対象月の初日に児童であるかで判定する（asm-month）。"),
        "act-4-1-1": statute(snap, ACT, "児童扶養手当法第4条第1項第1号",
                             ["次のイからホまでのいずれかに該当する児童の母が当該児童を監護する場合",
                              "父母が婚姻を解消した児童", "父が死亡した児童",
                              "父が政令で定める程度の障害の状態にある児童", "父の生死が明らかでない児童"],
                             "母に対する支給要件。"),
        "act-4-1-2": statute(snap, ACT, "児童扶養手当法第4条第1項第2号",
                             "次のイからホまでのいずれかに該当する児童の父が当該児童を監護し、かつ、これと生計を"
                             "同じくする場合",
                             "父に対する支給要件。"),
        "act-4-2": statute(snap, ACT, "児童扶養手当法第4条第2項",
                           ["日本国内に住所を有しないとき。",
                            "児童福祉法（昭和二十二年法律第百六十四号）第六条の四に規定する里親に委託されているとき。",
                            "父と生計を同じくしているとき。", "母と生計を同じくしているとき。",
                            "母の配偶者（前項第一号ハに規定する政令で定める程度の障害の状態にある父を除く。）に"
                            "養育されているとき。"],
                           "児童に関する除外事由（前項の規定にかかわらず支給しない）。"),
        "act-4-3": statute(snap, ACT, "児童扶養手当法第4条第3項",
                           "日本国内に住所を有しないときは、支給しない。",
                           "受給資格者の国内住所要件。"),
        "act-5-1": statute(snap, ACT, "児童扶養手当法第5条第1項",
                           "手当は、月を単位として支給するものとし、その額は、一月につき、四万千百円とする。",
                           "本則の手当額。施行令第2条の2で読み替える。"),
        "order-2-2": statute(snap, ORDER, "児童扶養手当法施行令第2条の2第1項",
                             "令和二年四月以降の月分の児童扶養手当（以下「手当」という。）については、法第五条第一項中"
                             "「四万千百円」とあるのは、「四万三千百六十円」と読み替えて",
                             "令和2年4月以降の手当額 43,160円。", kind="regulation"),
        "act-5-2": statute(snap, ACT, "児童扶養手当法第5条第2項",
                           ["（以下「監護等児童」という。）が二人以上である父、母又は養育者に支給する手当の額は、前項の規定にかかわらず",
                            "基本額対象監護等児童及び第一加算額対象監護等児童以外の監護等児童をいう。"],
                           "監護等児童が2人以上のときの加算額。2人目は第一加算額、3人目以降は1人につき第二加算額。"),
        "order-2-2-add": statute(snap, ORDER, "児童扶養手当法施行令第2条の2第2項・第3項",
                                 ["法第五条第二項第一号中「一万円」とあるのは、「一万百九十円」と読み替えて",
                                  "法第五条第二項第二号中「六千円」とあるのは、「六千百十円」と読み替えて"],
                                 "令和2年4月以降の加算額。第一加算額 10,190円、第二加算額 6,110円。",
                                 kind="regulation"),
        "order-2-4-45": statute(snap, ORDER, "児童扶養手当法施行令第2条の4第2項（表）・第4項・第5項",
                                ["基本額一部支給停止額に第一加算額一部支給停止額を加えて得た額",
                                 "〇・〇〇三五五二四を乗じて得た額",
                                 "〇・〇〇二一二五九を乗じて得た額",
                                 "次項及び第五項において同じ。"],
                                "監護等児童が2人以上のときの一部支給停止額。控除額は第3項と同じ（次項及び第五項において同じ）。",
                                kind="regulation"),
        "act-7-1": statute(snap, ACT, "児童扶養手当法第7条第1項",
                           "手当の支給は、受給資格者が前条の規定による認定の請求をした日の属する月の翌月",
                           "支給開始月。"),
        "act-9-1": statute(snap, ACT, "児童扶養手当法第9条第1項",
                           "政令で定める額以上であるときは、その年の十一月から翌年の十月までは、政令の定めるところに"
                           "より、その全部又は一部を支給しない。",
                           "本人所得による支給制限。対象月は令和2年11月〜令和3年10月、前年＝令和元年。"),
        "act-10": statute(snap, ACT, "児童扶養手当法第10条",
                          "扶養義務者でその父若しくは母と生計を同じくするものの前年の所得が、その者の扶養親族等の"
                          "有無及び数に応じて、政令で定める額以上であるときは、その年の十一月から翌年の十月までは、"
                          "支給しない。",
                          "配偶者・扶養義務者の所得による全部停止。"),
        "order-2-4-1": statute(snap, ORDER, "児童扶養手当法施行令第2条の4第1項（表）",
                               ["扶養親族等及び児童がないときは、四十九万円とし",
                                "八七〇、〇〇〇円に扶養親族等又は児童のうち一人を除いた扶養親族等又は児童一人につき"
                                "三八〇、〇〇〇円を加算した額"],
                               "全部支給の所得限度額。0人49万、n人 87万+38万(n-1)（老人等10万・特定15万加算）"
                               "= 49万+38万n として統一した。", kind="regulation"),
        "order-2-4-2": statute(snap, ORDER, "児童扶養手当法施行令第2条の4第2項（表）",
                               ["一、九二〇、〇〇〇円",
                                "一、九二〇、〇〇〇円に当該扶養親族等又は児童一人につき三八〇、〇〇〇円を加算した額"],
                               "一部支給の所得上限（これ以上は全部停止）。一部支給停止額は監護等児童の数に応じて第四欄の額を用いる。",
                               kind="regulation"),
        "order-2-4-3": statute(snap, ORDER, "児童扶養手当法施行令第2条の4第3項",
                               "〇・〇二三〇五五九を乗じて得た額（その額に、五円未満の端数があるときはこれを切り捨てる"
                               "ものとし、五円以上十円未満の端数があるときはこれを十円に切り上げるものとする。）に十円を"
                               "加えて得た額とする。",
                               "基本額一部支給停止額。", kind="regulation"),
        "order-2-4-8": statute(snap, ORDER, "児童扶養手当法施行令第2条の4第8項（表）",
                               ["同条に規定する扶養親族等がないときは、二百三十六万円とし",
                                "二、七四〇、〇〇〇円に扶養親族等のうち一人を除いた扶養親族等一人につき"
                                "三八〇、〇〇〇円を加算した額"],
                               "第10条の所得限度額。老人扶養親族の加算はMVP対象外。", kind="regulation"),
        "order-old-4-1": statute("transitional-income-2019", ORDER,
                                 "児童扶養手当法施行令第4条第1項（令和2年政令第270号による改正前）",
                                 ["総所得金額等合計額",
                                  "その監護する児童の父から当該児童の養育に必要な費用の支払として受ける金品その他の"
                                  "経済的な利益に係る所得の金額の百分の八十に相当する金額（一円未満の端数があるときは、"
                                  "これを四捨五入して得た金額）の合計額から八万円を控除した額"],
                                 "令和元年所得に適用される旧規定。総所得金額等合計額は外部の課税資料に基づく入力。",
                                 kind="regulation"),
        "order-old-4-2": statute("transitional-income-2019", ORDER,
                                 "児童扶養手当法施行令第4条第2項（令和2年政令第270号・第381号による改正前）",
                                 ["その控除の対象となつた障害者一人につき二十七万円（当該障害者が同号に規定する特別障害者"
                                  "である場合には、四十万円）",
                                  "当該雑損控除額、医療費控除額、小規模企業共済等掛金控除額又は配偶者特別控除額に相当する額"],
                                 "所得からの控除。寡婦控除（第3号）は母及び父を除くため対象外。", kind="regulation"),
        "suppl-270-5": statute(snap, ORDER, "令和2年政令第270号附則第5条",
                               "令和元年以前の年の所得による当該支給の制限及び返還については、なお従前の例による。",
                               "令和元年所得には改正前の第4条第1項を適用する。", kind="supplementary"),
        "asm-month": model_assumption(
            "支給要件は対象月の初日の事実で判定する。対象月は令和2年11月〜令和3年3月"
            "（所得の基準年＝令和元年、年金額＝令和2年度）。"),
        "asm-external": model_assumption(
            "監護・生計同一・障害の状態・住所・里親委託・課税上の所得金額・控除額・扶養親族数は、"
            "外部の認定済み事実または課税資料に基づく値として入力し、エンジンは推定しない。"),
        "asm-scope": model_assumption(
            "MVPの対象: 国内居住、監護等児童は3人まで、受給資格者は父または母、本人の公的年金は障害基礎年金のみ。"),
        "asm-multi-child": model_assumption(
            "支給要件は1人目の児童について判定し、監護等児童の数は外部の認定済み事実として入力する。"
            "2人目以降の児童は監護等児童であるものとし、子の加算の判定に要る事実（生年月日、生計維持、障害等級）だけを入力する。"),
        "cfa-qa": OFFICIAL_CFA_QA,
    }
    if variant == "before":
        S["act-13-2-2"] = statute(snap, ACT, "児童扶養手当法第13条の2第2項第1号（改正前）",
                                  "老齢福祉年金以外の公的年金給付を受けることができるとき。",
                                  "障害基礎年金を含む公的年金給付全体による支給制限。")
        S["order-6-4"] = statute(
            snap, ORDER, "児童扶養手当法施行令第6条の4（改正前）",
            ["公的年金給付等合算額（同項第一号に規定する公的年金給付の額及び同項第二号に規定する遺族補償等の額を"
             "合算して得た額をいう。以下この項において同じ。）が当該各号に定める額未満であるときは手当のうち"
             "公的年金給付等合算額に相当する部分について",
             "法第十三条の二第二項第一号に規定する公的年金給付の額に加算が行われるときは、その加算された後の額による。",
             "当該公的年金給付の額を十二で除して得た額（その額に一円未満の端数があるときは、これを切り捨てて得た額）"
             "による。",
             "前各号の規定によつて計算した額に、五円未満の端数があるときはこれを切り捨てるものとし、五円以上十円未満"
             "の端数があるときはこれを十円に切り上げるものとする。"],
            "子の加算を含む年金月額相当額と手当額を比較。", kind="regulation")
    else:
        S["act-13-2-2"] = statute(snap, ACT, "児童扶養手当法第13条の2第2項第1号（改正後）",
                                  "国民年金法の規定に基づく障害基礎年金その他障害を支給事由とする政令で定める給付"
                                  "（次項において「障害基礎年金等」という。）及び",
                                  "障害基礎年金等は第2項の対象から除外される。")
        S["act-13-2-3"] = statute(snap, ACT, "児童扶養手当法第13条の2第3項",
                                  "当該障害基礎年金等の給付（子を有する者に係る加算に係る部分に限る。）の額に相当する額を"
                                  "支給しない。",
                                  "子の加算部分に限った支給制限。")
        S["order-6-6-caps"] = statute(
            snap, ORDER, "児童扶養手当法施行令第6条の6第2項第3号",
            ["イに規定する児童別障害基礎年金等加算額は、支給要件該当児童ごとの障害基礎年金等の給付（法第十三条の二第三項に"
             "規定する加算に係る部分に限る。）の額を合算して計算する。",
             "第一順位児童（支給要件該当児童のうちロ本文の規定によつて計算した児童別障害基礎年金等加算額が最も低い額である者",
             "五千円", "三千円"],
            "児童別の子の加算額（月額）を低い順に並べ、最も低い児童は上限なし、次の児童は5,000円、それ以外は3,000円を上限として合算する。"
            "第2号の十二で除す計算は児童ごとに行うと解した。",
            kind="regulation", review="interpretation_review_needed")
        S["order-6-6"] = statute(
            snap, ORDER, "児童扶養手当法施行令第6条の6",
            ["障害基礎年金等加算額（障害基礎年金等の給付のうち同項に規定する加算に係る部分の額をいう。以下この項において"
             "同じ。）が当該各号に定める額未満であるときは手当のうち障害基礎年金等加算額に相当する部分について",
             "当該給付の額を十二で除して得た額（その額に一円未満の端数があるときは、これを切り捨てて得た額）による。",
             "前三号の規定によつて計算した額に、五円未満の端数があるときはこれを切り捨てるものとし、五円以上十円未満の"
             "端数があるときはこれを十円に切り上げるものとする。"],
            "子の加算部分の月額相当額と手当額を比較。", kind="regulation")
        S["suppl-40-13"] = statute(
            snap, ACT, "令和2年法律第40号附則第13条第1項",
            ["令和三年六月三十日までの間に児童扶養手当法第六条の規定による認定の請求をしたときは",
             "令和三年三月一日において現に児童扶養手当法の規定による児童扶養手当の支給要件に該当している者（同日に"
             "おいて当該支給要件に該当するに至った者を除く。）",
             "その者が当該認定の請求に係る児童扶養手当の支給要件に該当するに至った日又は障害基礎年金等の受給権を"
             "有するに至った日のいずれか遅い日の属する月の翌月"],
            "経過措置。請求期限と支給開始月。", kind="supplementary",
            review="interpretation_review_needed")
        S["asm-transition"] = model_assumption(
            "附則第13条の「障害基礎年金等を受けているもの」は認定請求日に受給権を有し支給停止されていないことで判定し、"
            "請求は令和3年3月1日以後になされたものに限って附則を適用する。")
    if income_includes_nontaxable:
        S["order-6-7"] = statute(
            snap, ORDER, "児童扶養手当法施行令第6条の7",
            "受給資格者が法第十三条の二第三項の規定の適用を受ける場合における第三条並びに第四条第一項及び第二項",
            "第13条の2第3項の適用を受ける者は非課税公的年金給付等を所得に含める。", kind="regulation")
        S["suppl-318-3"] = statute(
            snap, ORDER, "令和2年政令第318号附則第3項",
            "非課税公的年金給付等についても所得税法第三十五条第三項に規定する公的年金等とみなして同条第二項第一号の"
            "規定により計算した金額と同項第二号の規定により計算した金額とを合算した金額を同条第一項に規定する雑所得の"
            "金額として計算するものとする",
            "令和元年所得に適用される旧第4条第1項の読替え。非課税年金を公的年金等とみなした雑所得額を加える。",
            kind="supplementary", review="interpretation_review_needed")
        S["asm-misc-income"] = model_assumption(
            "非課税公的年金給付等に係る雑所得の額（所得税法第35条第2項の計算結果）は外部で算定した値を入力する。"
            "本人に課税の公的年金等はないものとする（あれば公的年金等控除を合算して計算する必要があり対象外）。")

    inputs: dict[str, Any] = {
        "target_month": {"type": "Int", "unit": YM, "min": 202011, "max": 202103,
                         "description": "支給対象月（YYYYMM）", "sources": ["asm-month"]},
        "claimant_role": {"type": "Enum", "values": ["mother", "father"],
                          "description": "受給資格者が母か父か", "sources": ["asm-scope"]},
        "child_reason": {"type": "Enum",
                         "values": ["divorce", "other_parent_deceased", "other_parent_disabled",
                                    "other_parent_unknown", "cabinet_order_other", "none"],
                         "origin": "external_fact", "sources": ["asm-external"],
                         "description": "第4条第1項各号イ〜ホのいずれに該当するか（noneは該当なし）"},
        "claimant_cares_for_child": {"type": "Bool", "origin": "external_fact",
                                     "sources": ["asm-external"], "description": "監護している"},
        "claimant_shares_livelihood_with_child": {"type": "Bool", "origin": "external_fact",
                                                  "sources": ["asm-external"],
                                                  "description": "児童と生計を同じくする"},
        "n_children": {"type": "Int", "min": 1, "max": 3, "origin": "external_fact",
                       "sources": ["act-5-2", "asm-multi-child"],
                       "description": "監護等児童の数（第5条第2項）"},
        "child_birth_year": {"type": "Int", "min": 1990, "max": 2021},
        "child_birth_month": {"type": "Int", "min": 1, "max": 12},
        "child_birth_day": {"type": "Int", "min": 1, "max": 31},
        "child_disabled_state": {"type": "Bool", "origin": "external_fact",
                                 "sources": ["asm-external"],
                                 "description": "児童が政令（施行令別表第一）で定める程度の障害の状態にある"},
        "child_resides_in_japan": {"type": "Bool", "origin": "external_fact",
                                   "sources": ["asm-external"]},
        "claimant_resides_in_japan": {"type": "Bool", "origin": "external_fact",
                                      "sources": ["asm-external"]},
        "child_in_foster_care": {"type": "Bool", "origin": "external_fact",
                                 "sources": ["asm-external"]},
        "child_shares_livelihood_with_other_parent": {"type": "Bool", "origin": "external_fact",
                                                      "sources": ["asm-external"]},
        "other_parent_disabled": {"type": "Bool", "origin": "external_fact",
                                  "sources": ["asm-external"],
                                  "description": "他方の親が政令で定める程度の障害の状態にある"},
        "child_raised_by_claimant_spouse": {"type": "Bool", "origin": "external_fact",
                                            "sources": ["asm-external"]},
        "claimant_spouse_is_other_parent": {"type": "Bool", "origin": "external_fact",
                                            "sources": ["asm-external"]},
        "other_parent_eligible_same_child": {"type": "Bool", "origin": "assumption",
                                             "sources": ["asm-scope"],
                                             "description": "他方の親も同一児童について支給要件に該当（第4条の2、対象外）"},
        "claimant_total_income_2019": {"type": "Int", "unit": JPY_Y, "min": 0, "max": 100000000,
                                       "origin": "external_fact", "sources": ["order-old-4-1"],
                                       "description": "令和元年の総所得金額等合計額（非課税年金を含まない課税資料上の額）"},
        "support_received_2019": {"type": "Int", "unit": JPY_Y, "min": 0, "max": 100000000,
                                  "origin": "external_fact", "sources": ["order-old-4-1"],
                                  "description": "児童の他方の親から受けた養育費等の額"},
        "nontaxable_pension_misc_income_2019": {
            "type": "Int", "unit": JPY_Y, "min": 0, "max": 100000000, "origin": "external_fact",
            "sources": ["asm-external"],
            "description": "令和元年の非課税公的年金給付等を公的年金等とみなして計算した雑所得の額（外部算定）"},
        "deduction_misc_2019": {"type": "Int", "unit": JPY_Y, "min": 0, "max": 100000000,
                                "origin": "external_fact", "sources": ["order-old-4-2"],
                                "description": "雑損・医療費・小規模企業共済等掛金・配偶者特別控除の額"},
        "n_disabled_deduction": {"type": "Int", "min": 0, "max": 9, "origin": "external_fact",
                                 "sources": ["order-old-4-2"], "description": "障害者控除の対象人数（特別障害者を除く）"},
        "n_special_disabled_deduction": {"type": "Int", "min": 0, "max": 9,
                                         "origin": "external_fact", "sources": ["order-old-4-2"],
                                         "description": "特別障害者控除の対象人数"},
        "n_dependents": {"type": "Int", "min": 0, "max": 9, "origin": "external_fact",
                         "sources": ["order-2-4-1"], "description": "扶養親族等及び児童の数（第9条）"},
        "n_elderly_dependents": {"type": "Int", "min": 0, "max": 9, "origin": "external_fact",
                                 "sources": ["order-2-4-1"],
                                 "description": "うち70歳以上の同一生計配偶者・老人扶養親族の数"},
        "n_specific_dependents": {"type": "Int", "min": 0, "max": 9, "origin": "external_fact",
                                  "sources": ["order-2-4-1"], "description": "うち特定扶養親族等の数"},
        "has_obligor": {"type": "Bool", "origin": "external_fact", "sources": ["act-10"],
                        "description": "生計を同じくする配偶者または扶養義務者がいる"},
        "obligor_income_2019": {"type": "Int", "unit": JPY_Y, "min": 0, "max": 100000000,
                                "origin": "external_fact", "sources": ["act-10"],
                                "description": "扶養義務者等の令和元年の所得の額（施行令第4条により算定済みの額）"},
        "obligor_n_dependents": {"type": "Int", "min": 0, "max": 9, "origin": "external_fact",
                                 "sources": ["order-2-4-8"]},
        "dbp_receivable": {"type": "Bool", "origin": "external_fact", "sources": ["asm-external"],
                           "description": "受給資格者が障害基礎年金の受給権を有する"},
        "dbp_fully_suspended": {"type": "Bool", "origin": "external_fact",
                                "sources": ["asm-external"]},
        "dbp_partially_suspended": {"type": "Bool", "origin": "external_fact",
                                    "sources": ["asm-external"]},
        "dbp_grade": {"type": "Enum", "values": ["grade1", "grade2"], "origin": "external_fact",
                      "sources": ["asm-external"]},
        "child_maintained_by_claimant": {"type": "Bool", "origin": "external_fact",
                                         "sources": ["asm-external"],
                                         "description": "国民年金法上、受給資格者によって生計を維持している子"},
        "child_pension_disability_grade": {"type": "Bool", "origin": "external_fact",
                                           "sources": ["asm-external"],
                                           "description": "子が国民年金法の障害等級に該当する障害の状態にある"},
        "claim_date": {"type": "Int", "unit": YMD, "min": 20200101, "max": 20211231,
                       "description": "認定請求日", "sources": ["act-7-1"]},
        "eligibility_start_date": {"type": "Int", "unit": YMD, "min": 20000101, "max": 20211231,
                                   "description": "支給要件に該当するに至った日", "sources": ["act-7-1"]},
    }
    for i in (2, 3):
        y, m, d = child_fields(i)
        inputs[y] = {"type": "Int", "min": 1990, "max": 2021}
        inputs[m] = {"type": "Int", "min": 1, "max": 12}
        inputs[d] = {"type": "Int", "min": 1, "max": 31}
        inputs[f"child{i}_maintained_by_claimant"] = {
            "type": "Bool", "origin": "external_fact", "sources": ["asm-multi-child"],
            "description": f"{i}人目の児童が国民年金法上、受給資格者によって生計を維持されている"}
        inputs[f"child{i}_pension_disability_grade"] = {
            "type": "Bool", "origin": "external_fact", "sources": ["asm-multi-child"],
            "description": f"{i}人目の児童が国民年金法の障害等級に該当する障害の状態にある"}
    if after_adjust:
        inputs["dbp_right_date"] = {"type": "Int", "unit": YMD, "min": 19900101, "max": 20211231,
                                    "description": "障害基礎年金等の受給権を有するに至った日",
                                    "sources": ["suppl-40-13"]}

    ineligible = is_("eligibility", "ineligible")
    eligible = is_("eligibility", "eligible")
    mother = EQ(V("claimant_role"), E("mother"))
    father = EQ(V("claimant_role"), E("father"))

    constants: dict[str, Any] = {
        "allowance_full": {"type": "Int", "unit": JPY_M, "value": 43160,
                           "sources": ["act-5-1", "order-2-2"]},
        "limit_full_base": {"type": "Int", "unit": JPY_Y, "value": 490000,
                            "sources": ["order-2-4-1"]},
        "limit_stop_base": {"type": "Int", "unit": JPY_Y, "value": 1920000,
                            "sources": ["order-2-4-2"]},
        "per_dependent": {"type": "Int", "unit": JPY_Y, "value": 380000,
                          "sources": ["order-2-4-1", "order-2-4-2"]},
        "per_elderly": {"type": "Int", "unit": JPY_Y, "value": 100000, "sources": ["order-2-4-1"]},
        "per_specific": {"type": "Int", "unit": JPY_Y, "value": 150000,
                         "sources": ["order-2-4-1"]},
        "first_addition": {"type": "Int", "unit": JPY_M, "value": 10190,
                           "sources": ["act-5-2", "order-2-2-add"]},
        "second_addition": {"type": "Int", "unit": JPY_M, "value": 6110,
                            "sources": ["act-5-2", "order-2-2-add"]},
        "first_addition_rate": {"type": "Rational", "value": "0.0035524", "sources": ["order-2-4-45"]},
        "second_addition_rate": {"type": "Rational", "value": "0.0021259", "sources": ["order-2-4-45"]},
        "partial_rate": {"type": "Rational", "value": "0.0230559", "sources": ["order-2-4-3"]},
        "partial_add": {"type": "Int", "unit": JPY_M, "value": 10, "sources": ["order-2-4-3"]},
        "flat_deduction": {"type": "Int", "unit": JPY_Y, "value": 80000,
                           "sources": ["order-old-4-1"]},
        "support_ratio": {"type": "Rational", "value": "0.8", "sources": ["order-old-4-1"]},
        "disabled_deduction": {"type": "Int", "unit": JPY_Y, "value": 270000,
                               "sources": ["order-old-4-2"]},
        "special_disabled_deduction": {"type": "Int", "unit": JPY_Y, "value": 400000,
                                       "sources": ["order-old-4-2"]},
        "obligor_limit_base": {"type": "Int", "unit": JPY_Y, "value": 2360000,
                               "sources": ["order-2-4-8"]},
    }
    if after_adjust:
        constants["second_rank_cap"] = {"type": "Int", "unit": JPY_M, "value": 5000,
                                        "sources": ["order-6-6-caps"]}
        constants["other_rank_cap"] = {"type": "Int", "unit": JPY_M, "value": 3000,
                                       "sources": ["order-6-6-caps"]}
        constants["transition_enforcement_date"] = {"type": "Int", "unit": YMD, "value": 20210301,
                                                    "sources": ["suppl-40-13"]}
        constants["transition_deadline"] = {"type": "Int", "unit": YMD, "value": 20210630,
                                            "sources": ["suppl-40-13"]}
        constants["transition_first_month"] = {"type": "Int", "unit": YM, "value": 202103,
                                               "sources": ["suppl-40-13"]}

    pension_srcs = ["act-13-2-2"] + (["act-13-2-3", "order-6-6"] if after_adjust else ["order-6-4"])

    deps_term = op("add", op("mul", V("per_dependent"), V("n_dependents")),
                   op("mul", V("per_elderly"), V("n_elderly_dependents")),
                   op("mul", V("per_specific"), V("n_specific_dependents")))
    income_terms = [V("claimant_total_income_2019"),
                    ROUND(op("mul", V("support_received_2019"), V("support_ratio")), 1, "half_up")]
    if income_includes_nontaxable:
        income_terms.append(ITE(V("article_13_2_3_applies"),
                                V("nontaxable_pension_misc_income_2019"), C(0, JPY_Y)))
    income_sources = ["order-old-4-1", "order-old-4-2", "suppl-270-5"] + (
        ["order-6-7", "suppl-318-3", "asm-misc-income"] if income_includes_nontaxable else [])

    derived: dict[str, Any] = {
        "child_fy_reach18": {"type": "Int", "sources": ["act-3-1", "asm-month"],
                             "expr": birth_fy_reach18()},
        "target_fy": {"type": "Int", "sources": ["asm-month"],
                      "expr": fiscal_year_of_month(op("reunit", V("target_month"), to="1",
                                                        reason="YYYYMM から年度を算出"))},
        "child_is_jido": {
            "type": "Bool", "sources": ["act-3-1", "asm-month"],
            "expr": OR(op("le", V("target_fy"), V("child_fy_reach18")),
                       AND(under20_at_month_start(V("target_month")), V("child_disabled_state")))},
        "pension_can_receive": {"type": "Bool", "sources": ["act-13-2-2"],
                                "expr": V("pension.can_receive")},
        "income_amount": {
            "type": "Int", "unit": JPY_Y, "sources": income_sources,
            "expr": op("sub", op("add", *income_terms), V("flat_deduction"),
                       V("deduction_misc_2019"),
                       op("mul", V("disabled_deduction"), V("n_disabled_deduction")),
                       op("mul", V("special_disabled_deduction"),
                          V("n_special_disabled_deduction")))},
        "limit_full": {"type": "Int", "unit": JPY_Y, "sources": ["order-2-4-1"],
                       "expr": op("add", V("limit_full_base"), deps_term)},
        "limit_stop": {"type": "Int", "unit": JPY_Y, "sources": ["order-2-4-2"],
                       "expr": op("add", V("limit_stop_base"), deps_term)},
        "partial_stop_amount": {
            "type": "Int", "unit": JPY_M, "sources": ["order-2-4-3"],
            "expr": op("add", op("reunit", ROUND(op("mul", V("partial_rate"),
                                                     op("sub", V("income_amount"),
                                                        V("limit_full"))), 10, "half_up"),
                                 to=JPY_M,
                                 reason="施行令第2条の4第3項は年額の所得に率を乗じた額を月額の一部支給停止額とする",
                                 sources=["order-2-4-3"]),
                       V("partial_add"))},
        "allowance_amount": {
            "type": "Int", "unit": JPY_M, "sources": ["act-5-1", "act-5-2", "order-2-2", "order-2-2-add"],
            "description": "手当の額（第5条。監護等児童の数に応じた加算を含む）",
            "expr": op("add", V("allowance_full"),
                       ITE(op("ge", V("n_children"), C(2)), V("first_addition"), C(0, JPY_M)),
                       ITE(EQ(V("n_children"), C(3)), V("second_addition"), C(0, JPY_M)))},
        "first_addition_stop": {
            "type": "Int", "unit": JPY_M, "sources": ["order-2-4-45"],
            "expr": op("add", op("reunit", ROUND(op("mul", V("first_addition_rate"),
                                     op("sub", V("income_amount"), V("limit_full"))), 10, "half_up"),
                 to=JPY_M, reason="施行令第2条の4第4項・第5項は年額の所得に率を乗じた額を月額の一部支給停止額とする",
                 sources=["order-2-4-45"]),
       V("partial_add"))},
        "second_addition_stop": {
            "type": "Int", "unit": JPY_M, "sources": ["order-2-4-45"],
            "expr": op("add", op("reunit", ROUND(op("mul", V("second_addition_rate"),
                                     op("sub", V("income_amount"), V("limit_full"))), 10, "half_up"),
                 to=JPY_M, reason="施行令第2条の4第4項・第5項は年額の所得に率を乗じた額を月額の一部支給停止額とする",
                 sources=["order-2-4-45"]),
       V("partial_add"))},
        "total_partial_stop": {
            "type": "Int", "unit": JPY_M, "sources": ["order-2-4-2", "order-2-4-45"],
            "description": "施行令第2条の4第2項の表の第四欄（監護等児童の数に応じた一部支給停止額）",
            "expr": op("add", V("partial_stop_amount"),
                       ITE(op("ge", V("n_children"), C(2)), V("first_addition_stop"), C(0, JPY_M)),
                       ITE(EQ(V("n_children"), C(3)), V("second_addition_stop"), C(0, JPY_M)))},
        "amount_after_income": {
            "type": "Int", "unit": JPY_M, "sources": ["act-9-1", "order-2-4-3", "order-2-4-45"],
            "expr": ITE(is_("income_restriction", "full"), V("allowance_amount"),
                        ITE(is_("income_restriction", "partial"),
                            op("sub", V("allowance_amount"), V("total_partial_stop")),
                            C(0, JPY_M)))},
        "obligor_limit": {"type": "Int", "unit": JPY_Y, "sources": ["order-2-4-8"],
                          "expr": op("add", V("obligor_limit_base"),
                                     op("mul", V("per_dependent"), V("obligor_n_dependents")))},
        "fully_stopped_by_income": {
            "type": "Bool", "sources": ["act-9-1", "act-10"],
            "expr": OR(is_("income_restriction", "stopped"), is_("obligor_restriction", "stopped"))},
        "adjustment_base": {
            "type": "Int", "unit": JPY_M, "sources": pension_srcs,
            "description": "併給調整の比較対象額（施行令第1項第1号: 一部停止後の額、第2号: 手当の額）",
            "expr": ITE(AND(is_("income_restriction", "partial"), NOT(V("fully_stopped_by_income"))),
                        V("amount_after_income"), V("allowance_amount"))},
    }
    if after_adjust:
        derived["article_13_2_3_applies"] = {
            "type": "Bool", "sources": ["act-13-2-3"],
            "expr": V("pension_can_receive")}
        for i in (1, 2, 3):
            derived[f"child{i}_addition_monthly"] = {
                "type": "Int", "unit": JPY_M, "sources": ["order-6-6", "order-6-6-caps"],
                "description": f"{i}人目の児童の児童別障害基礎年金等加算額（上限をかける前）",
                "expr": op("div", op("reunit", V(f"pension.child{i}_addition_annual"), to=JPY_M,
                                     reason="施行令第6条の6第2項第2号: 年額を十二で除して月額とする",
                                     sources=["order-6-6"]),
                           C(12))}
        m1, m2, m3 = (V(f"child{i}_addition_monthly") for i in (1, 2, 3))
        lo3 = op("min", m1, m2, m3)
        hi3 = op("max", m1, m2, m3)
        derived["capped_addition_total"] = {
            "type": "Int", "unit": JPY_M, "sources": ["order-6-6-caps"],
            "description": "児童別障害基礎年金等加算額を低い順に並べ、第一順位児童は上限なし、第二順位児童は5,000円、"
                           "それ以外は3,000円を上限として合算した額",
            "expr": ITE(EQ(V("n_children"), C(1)), m1,
                        ITE(EQ(V("n_children"), C(2)),
                            op("add", op("min", m1, m2),
                               op("min", op("max", m1, m2), V("second_rank_cap"))),
                            op("add", lo3,
                               op("min", op("sub", op("add", m1, m2, m3), lo3, hi3), V("second_rank_cap")),
                               op("min", hi3, V("other_rank_cap")))))}
        derived["pension_compared_monthly"] = {
            "type": "Int", "unit": JPY_M, "sources": ["order-6-6", "order-6-6-caps"],
            "description": "障害基礎年金等加算額（子の加算部分の月額相当）",
            "expr": ROUND(V("capped_addition_total"), 10, "half_up")}
        derived["pension_rule_applies"] = {"type": "Bool", "sources": ["act-13-2-3"],
                                           "expr": V("article_13_2_3_applies")}
    else:
        derived["pension_compared_monthly"] = {
            "type": "Int", "unit": JPY_M, "sources": ["order-6-4"],
            "description": "公的年金給付等合算額（子の加算を含む障害基礎年金の月額相当）",
            "expr": ROUND(op("div", op("reunit", V("pension.total_annual"), to=JPY_M,
                                        reason="施行令第6条の4第2項第3号: 年額を十二で除して月額とする",
                                        sources=["order-6-4"]),
                             C(12)), 10, "half_up")}
        derived["pension_rule_applies"] = {"type": "Bool", "sources": ["act-13-2-2"],
                                           "expr": V("pension_can_receive")}
    derived["pension_reduction"] = {
        "type": "Int", "unit": JPY_M, "sources": pension_srcs,
        "expr": ITE(is_("pension_adjustment", "stopped"), V("adjustment_base"),
                    ITE(is_("pension_adjustment", "reduced"), V("pension_compared_monthly"),
                        C(0, JPY_M)))}
    derived["monthly_amount"] = {
        "type": "Int", "unit": JPY_M, "sources": ["act-5-1", "act-9-1", "act-10"] + pension_srcs,
        "description": "対象月の手当月額（支給開始月より前かどうかは考慮しない）",
        "expr": ITE(OR(ineligible, V("fully_stopped_by_income"),
                       is_("pension_adjustment", "stopped")),
                    C(0, JPY_M),
                    op("sub", V("amount_after_income"), V("pension_reduction")))}
    derived["claim_month"] = {"type": "Int", "unit": YM, "sources": ["act-7-1"],
                              "expr": op("reunit", op("div", V("claim_date"), C(100)), to=YM,
                                         reason="日付(YYYYMMDD)の属する月(YYYYMM)",
                                         sources=["act-7-1"])}
    derived["regular_start_month"] = {"type": "Int", "unit": YM, "sources": ["act-7-1"],
                                      "expr": next_month(V("claim_month"))}
    if after_adjust:
        later = op("max", V("eligibility_start_date"), V("dbp_right_date"))
        derived["transition_2_start_month"] = {
            "type": "Int", "unit": YM, "sources": ["suppl-40-13"],
            "expr": next_month(op("reunit", op("div", later, C(100)), to=YM,
                                  reason="日付(YYYYMMDD)の属する月(YYYYMM)",
                                  sources=["suppl-40-13"]))}
        derived["start_month"] = {
            "type": "Int", "unit": YM, "sources": ["act-7-1", "suppl-40-13"],
            "expr": ITE(is_("start_rule", "transition_1"), V("transition_first_month"),
                        ITE(is_("start_rule", "transition_2"), V("transition_2_start_month"),
                            V("regular_start_month")))}
    else:
        derived["start_month"] = {"type": "Int", "unit": YM, "sources": ["act-7-1"],
                                  "expr": V("regular_start_month")}
    derived["payment_for_target_month"] = {
        "type": "Int", "unit": JPY_M, "sources": ["act-7-1"],
        "description": "対象月分として支給される額（支給開始月前は0）",
        "expr": ITE(op("ge", V("target_month"), V("start_month")), V("monthly_amount"),
                    C(0, JPY_M))}

    layers = {
        "eligibility": {"values": ["eligible", "ineligible"], "description": "受給資格（第4条）"},
        "income_restriction": {"values": ["not_applicable", "full", "partial", "stopped"],
                               "description": "本人所得による支給制限（第9条）"},
        "obligor_restriction": {"values": ["not_applicable", "not_restricted", "stopped"],
                                "description": "配偶者・扶養義務者の所得による支給制限（第10条）"},
        "pension_adjustment": {"values": ["not_applicable", "none", "reduced", "stopped"],
                               "description": "公的年金給付との併給調整（第13条の2）"},
    }
    if after_adjust:
        layers["start_rule"] = {"values": ["not_applicable", "regular", "transition_1",
                                           "transition_2"],
                                "description": "支給開始月の決定（第7条第1項・附則第13条）"}

    excl_mother = [
        ("X.child-abroad", NOT(V("child_resides_in_japan")), "act-4-2", "児童が国内に住所を有しない"),
        ("X.foster", V("child_in_foster_care"), "act-4-2", "児童が里親に委託されている"),
        ("X.claimant-abroad", NOT(V("claimant_resides_in_japan")), "act-4-3",
         "受給資格者が国内に住所を有しない"),
    ]
    rules: list[dict[str, Any]] = [
        {"id": "E.mother", "layer": "eligibility", "value": "eligible",
         "sources": ["act-4-1-1", "act-3-1"], "description": "第4条第1項第1号（母）",
         "when": AND(mother, V("child_is_jido"), op("in", V("child_reason"),
                                                     values=["divorce", "other_parent_deceased",
                                                             "other_parent_disabled",
                                                             "other_parent_unknown",
                                                             "cabinet_order_other"]),
                     V("claimant_cares_for_child"))},
        {"id": "E.father", "layer": "eligibility", "value": "eligible",
         "sources": ["act-4-1-2", "act-3-1"], "description": "第4条第1項第2号（父）",
         "when": AND(father, V("child_is_jido"), op("in", V("child_reason"),
                                                     values=["divorce", "other_parent_deceased",
                                                             "other_parent_disabled",
                                                             "other_parent_unknown",
                                                             "cabinet_order_other"]),
                     V("claimant_cares_for_child"), V("claimant_shares_livelihood_with_child"))},
        {"id": "N.not-jido", "layer": "eligibility", "value": "ineligible",
         "sources": ["act-3-1"], "description": "対象月に児童に該当しない",
         "when": NOT(V("child_is_jido"))},
        {"id": "N.no-reason", "layer": "eligibility", "value": "ineligible",
         "sources": ["act-4-1-1", "act-4-1-2"], "description": "第4条第1項各号イ〜ホに該当しない",
         "when": EQ(V("child_reason"), E("none"))},
        {"id": "N.not-cared", "layer": "eligibility", "value": "ineligible",
         "sources": ["act-4-1-1", "act-4-1-2"], "description": "監護していない",
         "when": NOT(V("claimant_cares_for_child"))},
        {"id": "N.father-no-livelihood", "layer": "eligibility", "value": "ineligible",
         "sources": ["act-4-1-2"], "description": "父が児童と生計を同じくしない",
         "when": AND(father, NOT(V("claimant_shares_livelihood_with_child")))},
    ]
    for rid, cond, src, desc in excl_mother:
        rules.append({"id": rid, "layer": "eligibility", "value": "ineligible", "sources": [src],
                      "description": desc, "when": cond, "overrides": ["E.mother", "E.father"]})
    rules += [
        {"id": "X.with-father", "layer": "eligibility", "value": "ineligible",
         "sources": ["act-4-2"], "description": "母に対する手当: 児童が父と生計を同じくする（障害の父を除く）",
         "when": AND(mother, V("child_shares_livelihood_with_other_parent"),
                     NOT(V("other_parent_disabled"))),
         "overrides": ["E.mother"]},
        {"id": "X.mother-spouse", "layer": "eligibility", "value": "ineligible",
         "sources": ["act-4-2"], "description": "母に対する手当: 母の配偶者に養育されている（障害の父を除く）",
         "when": AND(mother, V("child_raised_by_claimant_spouse"),
                     NOT(AND(V("claimant_spouse_is_other_parent"), V("other_parent_disabled")))),
         "overrides": ["E.mother"]},
        {"id": "X.with-mother", "layer": "eligibility", "value": "ineligible",
         "sources": ["act-4-2"], "description": "父に対する手当: 児童が母と生計を同じくする（障害の母を除く）",
         "when": AND(father, V("child_shares_livelihood_with_other_parent"),
                     NOT(V("other_parent_disabled"))),
         "overrides": ["E.father"]},
        {"id": "X.father-spouse", "layer": "eligibility", "value": "ineligible",
         "sources": ["act-4-2"], "description": "父に対する手当: 父の配偶者に養育されている（障害の母を除く）",
         "when": AND(father, V("child_raised_by_claimant_spouse"),
                     NOT(AND(V("claimant_spouse_is_other_parent"), V("other_parent_disabled")))),
         "overrides": ["E.father"]},
        # 第9条
        {"id": "I9.na", "layer": "income_restriction", "value": "not_applicable",
         "sources": ["act-9-1"], "description": "受給資格がない", "when": ineligible},
        {"id": "I9.full", "layer": "income_restriction", "value": "full",
         "sources": ["act-9-1", "order-2-4-1"], "description": "所得が全部支給の限度額未満",
         "when": AND(eligible, op("lt", V("income_amount"), V("limit_full")))},
        {"id": "I9.partial", "layer": "income_restriction", "value": "partial",
         "sources": ["act-9-1", "order-2-4-2"], "description": "一部支給停止",
         "when": AND(eligible, op("ge", V("income_amount"), V("limit_full")),
                     op("lt", V("income_amount"), V("limit_stop")))},
        {"id": "I9.stopped", "layer": "income_restriction", "value": "stopped",
         "sources": ["act-9-1", "order-2-4-2"], "description": "全部支給停止",
         "when": AND(eligible, op("ge", V("income_amount"), V("limit_stop")))},
        # 第10条
        {"id": "O.na", "layer": "obligor_restriction", "value": "not_applicable",
         "sources": ["act-10"], "description": "受給資格がない", "when": ineligible},
        {"id": "O.none", "layer": "obligor_restriction", "value": "not_restricted",
         "sources": ["act-10"], "description": "生計を同じくする扶養義務者等がいない",
         "when": AND(eligible, NOT(V("has_obligor")))},
        {"id": "O.below", "layer": "obligor_restriction", "value": "not_restricted",
         "sources": ["act-10", "order-2-4-8"], "description": "扶養義務者等の所得が限度額未満",
         "when": AND(eligible, V("has_obligor"),
                     op("lt", V("obligor_income_2019"), V("obligor_limit")))},
        {"id": "O.stopped", "layer": "obligor_restriction", "value": "stopped",
         "sources": ["act-10", "order-2-4-8"], "description": "扶養義務者等の所得が限度額以上",
         "when": AND(eligible, V("has_obligor"),
                     op("ge", V("obligor_income_2019"), V("obligor_limit")))},
        # 第13条の2
        {"id": "P.na", "layer": "pension_adjustment", "value": "not_applicable",
         "sources": pension_srcs, "description": "受給資格がない", "when": ineligible},
        {"id": "P.none", "layer": "pension_adjustment", "value": "none",
         "sources": pension_srcs, "description": "調整対象の年金を受けることができない",
         "when": AND(eligible, NOT(V("pension_rule_applies")))},
        {"id": "P.reduced", "layer": "pension_adjustment", "value": "reduced",
         "sources": pension_srcs, "description": "比較額が手当の額未満: 比較額に相当する部分を支給しない",
         "when": AND(eligible, V("pension_rule_applies"),
                     op("lt", V("pension_compared_monthly"), V("adjustment_base")))},
        {"id": "P.stopped", "layer": "pension_adjustment", "value": "stopped",
         "sources": pension_srcs, "description": "比較額が手当の額以上: 全部を支給しない",
         "when": AND(eligible, V("pension_rule_applies"),
                     op("ge", V("pension_compared_monthly"), V("adjustment_base")))},
    ]
    if after_adjust:
        t_common = AND(eligible, V("pension_can_receive"),
                       op("ge", V("claim_date"), V("transition_enforcement_date")),
                       op("le", V("claim_date"), V("transition_deadline")))
        rules += [
            {"id": "S.na", "layer": "start_rule", "value": "not_applicable",
             "sources": ["act-7-1"], "description": "受給資格がない", "when": ineligible},
            {"id": "S.regular", "layer": "start_rule", "value": "regular",
             "sources": ["act-7-1"], "description": "請求日の属する月の翌月から",
             "when": eligible},
            {"id": "S.transition-1", "layer": "start_rule", "value": "transition_1",
             "sources": ["suppl-40-13", "asm-transition"],
             "description": "附則第13条第1項第1号: 令和3年3月1日前から要件該当・障害基礎年金等受給",
             "when": AND(t_common,
                         op("lt", V("eligibility_start_date"), V("transition_enforcement_date")),
                         op("le", V("dbp_right_date"), V("transition_enforcement_date"))),
             "overrides": ["S.regular"]},
            {"id": "S.transition-2", "layer": "start_rule", "value": "transition_2",
             "sources": ["suppl-40-13", "asm-transition"],
             "description": "附則第13条第1項第2号: 令和3年3月1日〜6月30日に要件該当",
             "when": AND(t_common,
                         op("ge", V("eligibility_start_date"), V("transition_enforcement_date")),
                         op("le", V("eligibility_start_date"), V("transition_deadline"))),
             "overrides": ["S.regular"]},
        ]

    bind = {
        "judgment_month": V("target_month"),
        "receivable": V("dbp_receivable"),
        "fully_suspended": V("dbp_fully_suspended"),
        "partially_suspended": V("dbp_partially_suspended"),
        "grade": V("dbp_grade"),
        "child_maintained": V("child_maintained_by_claimant"),
        "child_birth_year": V("child_birth_year"),
        "child_birth_month": V("child_birth_month"),
        "child_birth_day": V("child_birth_day"),
        "child_disability_grade": V("child_pension_disability_grade"),
    }
    for i in (2, 3):
        y, m, d = child_fields(i)
        bind[f"child{i}_present"] = op("ge", V("n_children"), C(i))
        bind[f"child{i}_maintained"] = V(f"child{i}_maintained_by_claimant")
        bind[y], bind[m], bind[d] = V(y), V(m), V(d)
        bind[f"child{i}_disability_grade"] = V(f"child{i}_pension_disability_grade")

    birth_int = op("add", op("mul", C(10000), V("child_birth_year")),
                   op("mul", C(100), V("child_birth_month")), V("child_birth_day"))
    month_end = op("add", op("mul", C(100), op("reunit", V("target_month"), to="1",
                                               reason="YYYYMM を日付整数比較に用いる")), C(31))
    domain = [
        {"id": "dc.valid-target-month", "reason": "対象月は実在する年月（月は1〜12）に限る",
         "sources": ["asm-month"],
         "expr": AND(op("ge", op("mod", V("target_month"), C(100, YM)), C(1, YM)),
                     op("le", op("mod", V("target_month"), C(100, YM)), C(12, YM)))},
        {"id": "dc.valid-birth-date", "reason": "暦上存在する生年月日に限る", "sources": ["asm-month"],
         "expr": valid_date_parts("child_birth_year", "child_birth_month", "child_birth_day")},
        {"id": "dc.valid-birth-date-2", "reason": "暦上存在する生年月日に限る", "sources": ["asm-month"],
         "expr": valid_date_parts(*child_fields(2))},
        {"id": "dc.valid-birth-date-3", "reason": "暦上存在する生年月日に限る", "sources": ["asm-month"],
         "expr": valid_date_parts(*child_fields(3))},
        {"id": "dc.absent-children-normalized",
         "reason": "監護等児童の数を超える番号の児童の事実は使わないので、偽に固定する（入力の正規化）",
         "sources": ["asm-multi-child"],
         "expr": AND(op("implies", op("lt", V("n_children"), C(2)),
                        AND(NOT(V("child2_maintained_by_claimant")), NOT(V("child2_pension_disability_grade")))),
                     op("implies", op("lt", V("n_children"), C(3)),
                        AND(NOT(V("child3_maintained_by_claimant")), NOT(V("child3_pension_disability_grade")))))},
        {"id": "dc.child-born", "reason": "対象月の末日までに出生している児童に限る",
         "sources": ["asm-month"], "expr": op("le", birth_int, month_end)},
        {"id": "dc.valid-claim-date", "reason": "暦上存在する日付に限る", "sources": ["act-7-1"],
         "expr": valid_date_int("claim_date")},
        {"id": "dc.valid-eligibility-date", "reason": "暦上存在する日付に限る", "sources": ["act-7-1"],
         "expr": valid_date_int("eligibility_start_date")},
        {"id": "dc.claim-after-eligibility",
         "reason": "認定の請求は受給資格者が行う（第6条）ため、要件該当日以後に請求したものとする",
         "sources": ["act-7-1"],
         "expr": op("le", V("eligibility_start_date"), V("claim_date"))},
        {"id": "dc.reason-consistent",
         "reason": "第4条第1項第1号ハ・第2号ハ（他方の親の障害）を理由とする場合、他方の親は障害の状態にある",
         "sources": ["act-4-1-1"],
         "expr": op("implies", EQ(V("child_reason"), E("other_parent_disabled")),
                    V("other_parent_disabled"))},
        {"id": "dc.dependents-breakdown",
         "reason": "老人扶養親族等と特定扶養親族等は扶養親族等の内数",
         "sources": ["order-2-4-1"],
         "expr": op("le", op("add", V("n_elderly_dependents"), V("n_specific_dependents")),
                    V("n_dependents"))},
        {"id": "dc.no-obligor-income-when-absent",
         "reason": "扶養義務者等がいない場合はその所得を0とする（入力の正規化）", "sources": ["act-10"],
         "expr": op("implies", NOT(V("has_obligor")),
                    AND(EQ(V("obligor_income_2019"), C(0, JPY_Y)),
                        EQ(V("obligor_n_dependents"), C(0))))},
        {"id": "dc.no-4-2-adjustment",
         "reason": "第4条の2（父母双方が要件に該当する場合の調整）はMVP対象外", "sources": ["asm-scope"],
         "expr": NOT(V("other_parent_eligible_same_child"))},
        {"id": "dc.no-dbp-partial-suspension",
         "reason": "障害基礎年金の一部支給停止はMVP対象外", "sources": ["asm-scope"],
         "expr": NOT(V("dbp_partially_suspended"))},
        {"id": "dc.no-nontaxable-without-dbp",
         "reason": "非課税公的年金給付等は本人の障害基礎年金に限る（他の公的年金はMVP対象外）",
         "sources": ["asm-scope"],
         "expr": op("implies", NOT(V("dbp_receivable")),
                    EQ(V("nontaxable_pension_misc_income_2019"), C(0, JPY_Y)))},
    ]
    if after_adjust:
        domain += [
            {"id": "dc.valid-dbp-right-date", "reason": "暦上存在する日付に限る",
             "sources": ["suppl-40-13"], "expr": valid_date_int("dbp_right_date")},
            {"id": "dc.dbp-right-before-claim",
             "reason": "附則第13条の「受けているもの」を請求日時点で判定する仮定（asm-transition）",
             "sources": ["asm-transition"],
             "expr": op("implies", V("dbp_receivable"),
                        op("le", V("dbp_right_date"), V("claim_date")))},
        ]

    variant_meta = {
        "before": ("before-2021-03", "statute", {"from": "2021-01-01", "to": "2021-02-28"},
                   "児童扶養手当（改正前: 2021-02-28時点の法令）。障害基礎年金との併給調整は年金全体額で行う。"),
        "after": ("after-2021-03", "statute", {"from": "2021-03-01", "to": "2021-03-31"},
                  "児童扶養手当（改正後: 2021-03-01時点の法令）。障害基礎年金等は子の加算部分に限り調整し、"
                  "非課税公的年金給付等を所得に含める。"),
        "counterfactual": ("counterfactual-adjustment-only", "counterfactual",
                           {"from": None, "to": None},
                           "反実仮想モデル: 改正後の併給調整（子の加算部分のみ）と改正前の所得算定を組み合わせたもの。"
                           "実在した法令ではない。amendment.offset で効果を分離するためだけに用いる。"),
    }
    version_id, kind, period, desc = variant_meta[variant]
    assumptions = [
        {"id": "A-1", "text": "監護等児童は3人まで。支給要件は1人目の児童について判定し、監護等児童の数は外部の認定済み事実とする。",
         "sources": ["asm-scope", "asm-multi-child"]},
        {"id": "A-2", "text": "支給要件は対象月の初日の事実で判定する。対象月は令和2年11月〜令和3年3月。",
         "sources": ["asm-month"]},
        {"id": "A-3", "text": "総所得金額等合計額・控除額・扶養親族数・扶養義務者の所得の額は外部の課税資料から"
                              "算定済みの値を入力する。", "sources": ["asm-external"]},
        {"id": "A-4", "text": "受給資格者本人の公的年金給付は障害基礎年金のみ（他の年金・遺族補償等はない）。"
                              "児童側の公的年金（第13条の2第1項）もない。", "sources": ["asm-scope"]},
    ]
    if after_adjust:
        assumptions.append({"id": "A-5", "text": "附則第13条の『障害基礎年金等を受けているもの』は請求日時点で"
                                                 "判定し、請求は施行日以後に限る。",
                            "sources": ["asm-transition"]})
    if income_includes_nontaxable:
        assumptions.append({"id": "A-6", "text": "非課税公的年金給付等に係る雑所得の額は外部で算定した値。"
                                                 "本人に課税の公的年金等はない。",
                            "sources": ["asm-misc-income"]})
    unsupported = [
        {"id": "U-1", "text": "第4条の2（父母双方が要件該当）", "excluded_by": "dc.no-4-2-adjustment"},
        {"id": "U-2", "text": "障害基礎年金の一部支給停止", "excluded_by": "dc.no-dbp-partial-suspension"},
        {"id": "U-3", "text": "障害基礎年金以外の公的年金給付・遺族補償等", "excluded_by":
            "dc.no-nontaxable-without-dbp"},
        {"id": "U-4", "text": "養育者、4人以上の監護等児童、第12条（災害）、第13条の3（5年経過）、第7条第2項（災害による請求遅延）、"
                              "扶養義務者の老人扶養親族加算", "excluded_by": None},
    ]
    return {
        "schema_version": 1,
        "model_id": "child-rearing-allowance",
        "version_id": version_id,
        "kind": kind,
        "description": desc,
        "effective_period": period,
        "judgment_input": "target_month",
        "imports": [{"alias": "pension", "model": "../pension/dbp-fy2020.json", "bind": bind,
                     "sources": ["act-13-2-2"]}],
        "sources": S,
        "inputs": inputs,
        "constants": constants,
        "domain_constraints": domain,
        "derived": derived,
        "layers": layers,
        "rules": rules,
        "outputs": ["eligibility", "income_restriction", "obligor_restriction",
                    "pension_adjustment", "allowance_amount", "income_amount", "amount_after_income",
                    "pension_compared_monthly", "monthly_amount", "start_month",
                    "payment_for_target_month"],
        "assumptions": assumptions,
        "unsupported_cases": unsupported,
    }


def version_set() -> dict[str, Any]:
    return {
        "schema_version": 1,
        "set_id": "child-rearing-allowance",
        "description": "児童扶養手当モデルの施行期間の集合（実在した時点のモデルのみ。反実仮想モデルは含めない）",
        "versions": [
            {"version_id": "before-2021-03", "model": "before-2021-03.json"},
            {"version_id": "after-2021-03", "model": "after-2021-03.json"},
        ],
    }


def outputs() -> dict[Path, Any]:
    return {
        ROOT / "models/pension/dbp-fy2020.json": pension_model(),
        ROOT / "models/child-support/before-2021-03.json": child_support_model("before"),
        ROOT / "models/child-support/after-2021-03.json": child_support_model("after"),
        ROOT / "models/child-support/counterfactual-adjustment-only.json":
            child_support_model("counterfactual"),
        ROOT / "models/child-support/versions.json": version_set(),
    }


def render(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="fail if committed JSON is stale")
    args = ap.parse_args()
    stale = []
    for path, obj in outputs().items():
        text = render(obj)
        if args.check:
            if not path.exists() or path.read_text(encoding="utf-8") != text:
                stale.append(str(path.relative_to(ROOT)))
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            print(f"wrote {path.relative_to(ROOT)}")
    if stale:
        print("stale generated models: " + ", ".join(stale), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
