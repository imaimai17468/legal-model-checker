"""Generate the child-support check suites (independent hypotheses) as JSON.

The JSON files under checks/child-support/ are canonical. Run: uv run python tools/build_child_support_checks.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
def V(n): return {"op":"var","name":n}
def C(v,u=None):
    d={"op":"const","value":v}
    if u: d["unit"]=u
    return d
def E(v): return {"op":"const","value":v}
def op(n,*a,**k): return {"op":n,"args":list(a),**k}
M="JPY/month"
def save(p,obj): (ROOT / p).write_text(json.dumps(obj,ensure_ascii=False,indent=2)+"\n",encoding="utf-8")

structural = {
 "schema_version":1, "suite_id":"child-support-structural",
 "description":"児童扶養手当モデル（改正前・改正後の双方）に対する構造的性質と金額の健全性。性質はモデルの入出力だけを参照する。",
 "checks":[
  {"id":"struct.domain-nonempty","kind":"structural","check_type":"domain_nonempty",
   "hypothesis":"ドメイン制約を満たす入力が存在する（空虚な成立の排除）","expect":"WITNESS"},
  {"id":"struct.domain-nonempty-eligible-dbp","kind":"structural","check_type":"domain_nonempty",
   "hypothesis":"受給資格があり障害基礎年金を受けることができる入力が存在する（改正の対象者を含む領域であること）",
   "assume":op("and",op("eq",V("eligibility"),E("eligible")),V("dbp_receivable"),op("not",V("dbp_fully_suspended"))),
   "expect":"WITNESS"},
  {"id":"struct.coverage","kind":"structural","check_type":"coverage",
   "hypothesis":"対象領域の各入力について、各判定レイヤーで有効な規則が少なくとも1つある","expect":"PROPERTY_HOLDS"},
  {"id":"struct.exclusive","kind":"structural","check_type":"exclusive",
   "hypothesis":"同じ判定レイヤーで異なる値を与える規則が同時に有効にならない","expect":"PROPERTY_HOLDS"},
  {"id":"struct.reachability","kind":"structural","check_type":"reachability",
   "hypothesis":"すべての規則（例外を含む）が有効に適用される入力が存在する",
   "rationale":"改正前モデルでは、MVP領域（本人の公的年金は障害基礎年金のみ）において年金月額相当が常に手当額を上回るため、施行令第6条の4の一部制限（P.reduced）は到達不能となることが判明した。これは公式Q&Aの『これまでは…支給されませんでした』と整合する。改正前・改正後のモデルごとに期待値を記録する。",
   "expect":{"before-2021-03":"COUNTEREXAMPLE","default":"PROPERTY_HOLDS"}},
  {"id":"struct.contract","kind":"structural","check_type":"contract",
   "hypothesis":"児童扶養手当モデルの入力領域は、importした国民年金法モデルの入力条件（契約）を満たす","expect":"PROPERTY_HOLDS"},
  {"id":"payment.nonnegative","kind":"structural","check_type":"universal",
   "hypothesis":"最終支給額（手当月額・対象月の支給額）は負にならない",
   "property":op("and",op("ge",V("monthly_amount"),C(0,M)),op("ge",V("payment_for_target_month"),C(0,M))),
   "expect":"PROPERTY_HOLDS"},
  {"id":"payment.no-unsupported-payment","kind":"statutory","check_type":"universal",
   "hypothesis":"受給資格がなければ手当月額は0（遡及等の別レイヤーを除く）",
   "sources":["児童扶養手当法第4条"],
   "assume":op("eq",V("eligibility"),E("ineligible")),
   "property":op("eq",V("monthly_amount"),C(0,M)),"expect":"PROPERTY_HOLDS"},
  {"id":"payment.income-stop-zero","kind":"statutory","check_type":"universal",
   "hypothesis":"第9条・第10条で全部支給停止なら手当月額は0",
   "assume":op("or",op("eq",V("income_restriction"),E("stopped")),op("eq",V("obligor_restriction"),E("stopped"))),
   "property":op("eq",V("monthly_amount"),C(0,M)),"expect":"PROPERTY_HOLDS"},
  {"id":"payment.adjustment-bounds","kind":"structural","check_type":"universal",
   "hypothesis":"併給調整後の手当月額は、調整前（所得制限後）の額を超えない",
   "property":op("le",V("monthly_amount"),V("amount_after_income")),"expect":"PROPERTY_HOLDS"},
  {"id":"payment.upper-bound","kind":"statutory","check_type":"universal",
   "hypothesis":"児童1人の手当月額は、施行令第2条の2で読み替えた手当額 43,160円 を超えない",
   "property":op("le",V("monthly_amount"),C(43160,M)),"expect":"PROPERTY_HOLDS"},
  {"id":"payment.partial-positive","kind":"exploratory","check_type":"universal",
   "hypothesis":"所得による一部支給停止の場合、所得制限後の額は正（一部支給が実質的な全部停止にならない）",
   "assume":op("eq",V("income_restriction"),E("partial")),
   "property":op("gt",V("amount_after_income"),C(0,M)),"expect":"PROPERTY_HOLDS"},
  {"id":"payment.partial-min","kind":"exploratory","check_type":"existential",
   "hypothesis":"一部支給の最小額（10,180円）となる事例があるか（公式の令和2年度一部支給額の下限との照合）",
   "assume":op("eq",V("income_restriction"),E("partial")),
   "property":op("eq",V("amount_after_income"),C(10180,M)),"expect":"WITNESS"},
  {"id":"payment.partial-below-official-min","kind":"exploratory","check_type":"existential",
   "hypothesis":"一部支給で 10,180円 未満になる事例があるか",
   "assume":op("eq",V("income_restriction"),E("partial")),
   "property":op("lt",V("amount_after_income"),C(10180,M)),"expect":"NO_WITNESS"},
  {"id":"monotonic.income","kind":"policy","check_type":"monotonic",
   "hypothesis":"他の事実を固定して本人の総所得金額等合計額が増えると、手当月額は増加しない",
   "vary":["claimant_total_income_2019"],
   "assume":op("lt",V("a.claimant_total_income_2019"),V("b.claimant_total_income_2019")),
   "property":op("ge",V("a.monthly_amount"),V("b.monthly_amount")),"expect":"PROPERTY_HOLDS"},
  {"id":"monotonic.support","kind":"policy","check_type":"monotonic",
   "hypothesis":"他の事実を固定して養育費等の額が増えると、手当月額は増加しない",
   "vary":["support_received_2019"],
   "assume":op("lt",V("a.support_received_2019"),V("b.support_received_2019")),
   "property":op("ge",V("a.monthly_amount"),V("b.monthly_amount")),"expect":"PROPERTY_HOLDS"},
  {"id":"monotonic.nontaxable-pension","kind":"policy","check_type":"monotonic",
   "hypothesis":"他の事実を固定して非課税公的年金給付等に係る雑所得の額が増えると、手当月額は増加しない",
   "vary":["nontaxable_pension_misc_income_2019"],
   "assume":op("lt",V("a.nontaxable_pension_misc_income_2019"),V("b.nontaxable_pension_misc_income_2019")),
   "property":op("ge",V("a.monthly_amount"),V("b.monthly_amount")),"expect":"PROPERTY_HOLDS"},
  {"id":"monotonic.dependents","kind":"policy","check_type":"monotonic",
   "hypothesis":"他の事実を固定して扶養親族等の数が増えると、手当月額は減少しない",
   "vary":["n_dependents"],
   "assume":op("lt",V("a.n_dependents"),V("b.n_dependents")),
   "property":op("le",V("a.monthly_amount"),V("b.monthly_amount")),"expect":"PROPERTY_HOLDS"}
 ]}
save("checks/child-support/structural.json", structural)

def eq_all(names, aliases=("old","new")):
    return op("and",*[op("eq",V(f"{aliases[0]}.{n}"),V(f"{aliases[1]}.{n}")) for n in names])

dbp_on = op("and",V("dbp_receivable"),op("not",V("dbp_fully_suspended")))
amendment = {
 "schema_version":1, "suite_id":"child-support-amendment",
 "description":"2021年3月改正の前後比較。controlled（同一の仮想事実を両規則で評価、実際の判定ではない）を既定とする。",
 "comparison_mode":"controlled",
 "models":{"mid":"../../models/child-support/counterfactual-adjustment-only.json"},
 "checks":[
  {"id":"amendment.domain","kind":"structural","check_type":"diff_domain","models":["old","new"],
   "hypothesis":"共有入力について、両モデルの入力領域が一致する（一方だけが対象外とする入力がない）",
   "expect":"PROPERTY_HOLDS"},
  {"id":"amendment.new-eligible","kind":"exploratory","check_type":"diff_existential","models":["old","new"],
   "hypothesis":"改正前は手当月額0、改正後は正となる事例が存在するか（公式案内の改正効果の再現）",
   "sources":["こども家庭庁 Q&A Q1"],
   "property":op("and",op("eq",V("old.monthly_amount"),C(0,M)),op("gt",V("new.monthly_amount"),C(0,M))),
   "expect":"WITNESS"},
  {"id":"amendment.official-difference","kind":"statutory","check_type":"diff_universal","models":["old","new"],
   "hypothesis":"所得制限に該当しない障害基礎年金（子の加算あり）受給者は、改正前は全部停止、改正後は手当額と子の加算部分の月額の差額を受ける（Q&A Q1の記述）",
   "sources":["こども家庭庁 Q&A Q1"],
   "assume":op("and",op("eq",V("new.eligibility"),E("eligible")),op("eq",V("new.income_restriction"),E("full")),
               op("eq",V("new.obligor_restriction"),E("not_restricted")),dbp_on,V("child_maintained_by_claimant")),
   "property":op("and",op("eq",V("old.monthly_amount"),C(0,M)),
                 op("eq",V("new.monthly_amount"),op("sub",C(43160,M),V("new.pension_compared_monthly")))),
   "expect":"PROPERTY_HOLDS"},
  {"id":"amendment.decreased","kind":"exploratory","check_type":"diff_existential","models":["old","new"],
   "hypothesis":"改正後に手当月額が減少する事例が存在するか",
   "comparison_modes":["controlled"],
   "property":op("lt",V("new.monthly_amount"),V("old.monthly_amount")),"expect":"NO_WITNESS"},
  {"id":"amendment.unaffected","kind":"policy","check_type":"diff_universal","models":["old","new"],
   "hypothesis":"障害基礎年金を受けることができない者（改正対象外の対照群）では、手当月額・支給開始月・対象月の支給額が変わらない",
   "comparison_modes":["controlled"],
   "assume":op("not",dbp_on),
   "property":op("and",eq_all(["monthly_amount","start_month","payment_for_target_month","income_amount"])),
   "expect":"PROPERTY_HOLDS"},
  {"id":"amendment.income-only-for-dbp","kind":"statutory","check_type":"diff_universal","models":["old","new"],
   "hypothesis":"所得の範囲の見直しは障害基礎年金等を受けている受給資格者にのみ及ぶ（Q&A Q3）",
   "sources":["こども家庭庁 Q&A Q3"],
   "assume":op("not",dbp_on),
   "property":op("eq",V("old.income_amount"),V("new.income_amount")),"expect":"PROPERTY_HOLDS"},
  {"id":"amendment.income-includes-nontaxable","kind":"statutory","check_type":"diff_universal","models":["old","new"],
   "hypothesis":"障害基礎年金等を受けている受給資格者は、改正後は非課税公的年金給付等を含めて所得を算出する（Q&A Q2）",
   "sources":["こども家庭庁 Q&A Q2"],
   "rationale":"ミューテーション解析で、非課税年金を所得に算入しない誤り（施行令第6条の7の漏れ）を検出するチェックがないことが分かったため追加した。",
   "assume":op("and",op("eq",V("new.eligibility"),E("eligible")),dbp_on),
   "property":op("eq",V("new.income_amount"),op("add",V("old.income_amount"),V("nontaxable_pension_misc_income_2019"))),
   "expect":"PROPERTY_HOLDS"},
  {"id":"amendment.offset","kind":"exploratory","check_type":"diff_existential","models":["mid","new"],
   "hypothesis":"所得算定の変更（非課税年金の算入）が併給調整緩和の効果を弱める事例が存在するか（反実仮想モデル mid は併給調整のみ改正後）",
   "property":op("lt",V("new.monthly_amount"),V("mid.monthly_amount")),"expect":"WITNESS"},
  {"id":"amendment.offset-full","kind":"exploratory","check_type":"diff_existential","models":["old","mid","new"],
   "hypothesis":"併給調整の緩和だけなら支給されたが、所得算定の変更により改正後も0のままとなる事例（効果の完全な相殺）が存在するか",
   "property":op("and",op("eq",V("old.monthly_amount"),C(0,M)),op("gt",V("mid.monthly_amount"),C(0,M)),
                 op("eq",V("new.monthly_amount"),C(0,M))),"expect":"WITNESS"},
  {"id":"amendment.offset-full-bounded","kind":"exploratory","check_type":"diff_existential","models":["old","mid","new"],
   "hypothesis":"非課税年金に係る雑所得の額を50万円以下に限っても、効果の完全な相殺は起きるか",
   "rationale":"amendment.offset-full の事例は雑所得額が約143万円で、障害基礎年金のみでは大きすぎる可能性がある。モデルは雑所得額を外部入力とし年金額との整合を制約していない（open-issues OI-7）。50万円は分析上の上限であり法令上の値ではない。",
   "assume":op("le",V("nontaxable_pension_misc_income_2019"),C(500000,"JPY/year")),
   "property":op("and",op("eq",V("old.monthly_amount"),C(0,M)),op("gt",V("mid.monthly_amount"),C(0,M)),
                 op("eq",V("new.monthly_amount"),C(0,M))),"expect":"WITNESS"},
  {"id":"amendment.offset-never-below-old","kind":"policy","check_type":"diff_universal","models":["old","new"],
   "hypothesis":"所得算定の変更を含めても、改正後の手当月額は改正前を下回らない",
   "comparison_modes":["controlled"],
   "property":op("ge",V("new.monthly_amount"),V("old.monthly_amount")),"expect":"PROPERTY_HOLDS"}
 ]}
save("checks/child-support/amendment.json", amendment)

def ymd(n): return C(n,"YYYYMMDD")
def ym(n): return C(n,"YYYYMM")
t1_case = op("and", op("eq",V("eligibility"),E("eligible")), dbp_on,
             op("lt",V("eligibility_start_date"),ymd(20210301)), op("le",V("dbp_right_date"),ymd(20210301)))
temporal = {
 "schema_version":1, "suite_id":"child-support-temporal",
 "description":"適用するモデルの選択と、令和2年法律第40号附則第13条（経過措置）の時間的性質。改正後モデルに対して実行する。",
 "checks":[
  {"id":"temporal.unique-version","kind":"structural","check_type":"version_unique",
   "hypothesis":"2021-01-01〜2021-03-31 の各日に適用される児童扶養手当モデルが一意に定まる",
   "version_set":"../../models/child-support/versions.json",
   "range":{"from":"2021-01-01","to":"2021-03-31"},"expect":"PROPERTY_HOLDS"},
  {"id":"temporal.transition-deadline-in","kind":"statutory","check_type":"universal",
   "hypothesis":"施行日前から要件に該当し障害基礎年金を受けている者が令和3年6月30日までに請求すれば、支給開始月は令和3年3月",
   "sources":["令和2年法律第40号附則第13条第1項第1号","こども家庭庁 Q&A Q4"],
   "assume":op("and",t1_case,op("ge",V("claim_date"),ymd(20210301)),op("le",V("claim_date"),ymd(20210630))),
   "property":op("eq",V("start_month"),ym(202103)),"expect":"PROPERTY_HOLDS"},
  {"id":"temporal.transition-deadline-out","kind":"statutory","check_type":"universal",
   "hypothesis":"同じ者が令和3年7月1日以後に請求した場合は、請求日の属する月の翌月から（第7条第1項）",
   "sources":["児童扶養手当法第7条第1項","こども家庭庁 Q&A Q4"],
   "assume":op("and",t1_case,op("gt",V("claim_date"),ymd(20210630))),
   "property":op("eq",V("start_month"),V("regular_start_month")),"expect":"PROPERTY_HOLDS"},
  {"id":"temporal.transition-boundary-witness","kind":"exploratory","check_type":"existential",
   "hypothesis":"請求期限当日（令和3年6月30日）の請求で令和3年3月分が支給される事例",
   "assume":op("eq",V("claim_date"),ymd(20210630)),
   "property":op("and",op("eq",V("target_month"),ym(202103)),op("gt",V("payment_for_target_month"),C(0,M))),
   "expect":"WITNESS"},
  {"id":"temporal.transition-2-start","kind":"statutory","check_type":"universal",
   "hypothesis":"令和3年3月1日に新たに要件に該当した者は、期限内の請求で令和3年4月分から（Q&A p.3 の例）",
   "sources":["令和2年法律第40号附則第13条第1項第2号","こども家庭庁 Q&A p.3"],
   "rationale":"当初は受給権取得日の前提を置かずに記述し、受給権取得日が要件該当日より後の反例（附則第2号の『いずれか遅い日』により開始月が遅れる）が得られた。Q&Aの例は既に年金を受けている者を想定しているため、前提を明示した。",
   "assume":op("and",op("eq",V("eligibility"),E("eligible")),dbp_on,
               op("eq",V("eligibility_start_date"),ymd(20210301)),op("le",V("dbp_right_date"),ymd(20210301)),
               op("le",V("claim_date"),ymd(20210630))),
   "property":op("eq",V("start_month"),ym(202104)),"expect":"PROPERTY_HOLDS"},
  {"id":"temporal.transition-not-later","kind":"policy","check_type":"universal",
   "hypothesis":"経過措置による支給開始月は、第7条第1項による支給開始月より遅くならない（仮定 A-5 の下で）",
   "assume":op("eq",V("eligibility"),E("eligible")),
   "property":op("le",V("start_month"),V("regular_start_month")),"expect":"PROPERTY_HOLDS"},
  {"id":"temporal.transition-not-before-enforcement","kind":"policy","check_type":"universal",
   "hypothesis":"経過措置により施行日（令和3年3月）より前の月から支給が始まることはない",
   "assume":op("in",V("start_rule"),values=["transition_1","transition_2"]),
   "property":op("ge",V("start_month"),ym(202103)),"expect":"PROPERTY_HOLDS"}
 ]}
save("checks/child-support/temporal.json", temporal)
print("ok")
