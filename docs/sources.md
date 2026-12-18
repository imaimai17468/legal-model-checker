# 資料と利用条件

## 法令本文（e-Gov 法令API v2）

- **固定ファイル:** `sources/child-support/<snapshot>/<law_revision_id>.xml`
- **メタデータ:** `sources/manifest.json`（法令履歴ID・施行日・取得日時・SHA-256）
- **取得:** `lmc fetch --law-id ... --as-of YYYY-MM-DD --snapshot ... --group child-support`。これだけがネットワークを使うコマンドである。
- **照合:** `lmc sources` は、固定ファイルとマニフェストのハッシュをオフラインで照合する。`lmc validate --check-quotes` は、モデルが引用した条文が固定ファイルの本文に含まれることを確かめる。

**利用条件:** 法令の本文は著作権の目的とならない（著作権法第13条）。e-Gov 法令データの利用は e-Gov の利用規約に従う。再配布にあたっては出典（e-Gov 法令検索）を表示する。

## 公式資料（法令本文ではない）

公式資料のファイルは、再配布条件を確認していないためリポジトリに含めない。URL・取得日・SHA-256 だけを記録する（取得日 2026-12-18）。

| 資料 | URL | SHA-256 | 用途 |
|---|---|---|---|
| 厚労省 第51回社会保障審議会年金事業管理部会 資料（2020-09-10） | https://www.mhlw.go.jp/content/12508000/000669908.pdf | 9868ca653dec636823a395586a522e91a8d3418543e7d547cecef7832dae8880 | 令和2年度の障害基礎年金額・子の加算額の照合 |
| 厚労省 報道発表「令和2年度の年金額改定について」（2020-01-24） | https://www.mhlw.go.jp/content/12502000/000588114.pdf（取得時404。Internet Archive の保存物で確認） | b8a232c43d350ba3f8f449f39788f42e72c8d5d3912f72344722c18ffb0581d9 | 改定率の説明（OI-1） |
| 厚労省 通知 子発1030第1号（2020-10-30） | https://www.mhlw.go.jp/web/t_doc?dataId=00tc5415&dataType=1&pageNo=1 | b81a96becb0678b62037ab040c80ec4c9b1dda4f3144667b60ec194022aa1ec9 | 施行令第6条の4〜第6条の7の趣旨の確認 |
| こども家庭庁 Q&A（障害基礎年金等との調整） | https://www.cfa.go.jp/sites/default/files/node/basic_page/field_ref_resources/71de338f-5ed2-4c95-9848-3fd387d0b4d7/82eec366/20230401_policies_hitori-oya_fuyou-teate_03.pdf | 03dcc74d035be2f7d6e963e06f1ff954c8757b2b16f3c3f8c68e4558f9132262 | 改正効果・経過措置のテスト期待値 |
| こども家庭庁 リーフレット | https://www.cfa.go.jp/assets/contents/node/basic_page/field_ref_resources/71de338f-5ed2-4c95-9848-3fd387d0b4d7/6ef3718a/20230401_policies_hitori-oya_fuyou-teate_02.pdf | 42c5dfc699d4d1e4a04c806af8a5c0ebf1f7eb332863c2998271e8a2583af7e7 | 改正前後の説明図 |
| こども家庭庁 児童扶養手当のページ | https://www.cfa.go.jp/policies/hitori-oya/fuyou-teate/ | fc482085fc5f12c15fb889c19672f7aa1c1f53cd2e617cdeef9033a2c759adae | 改正の案内 |

**公式資料に計算例がない点:** Q&A には年金額を使った具体的な計算例がない。そのためテストの期待値は2種類に分けて書いている。Q&A の記述そのもの（「差額を受給できる」「3月分までさかのぼる」）は `official` とした。条文から手計算した値は `derived`（二次的な法令解釈）とした（`tests/regression/test_child_support_cases.py`）。

## 参考

- Catala: https://arxiv.org/abs/2103.03198
- Z3: https://github.com/Z3Prover/z3（z3-solver 4.13.4.0 に固定）
