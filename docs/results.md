# 結果と受け入れ条件（Definition of Done）

最終確認日: 2026-12-18。環境は Python 3.12.12、z3-solver 4.13.4.0、macOS（arm64）。

## 実行結果

| 項目 | 結果 |
|---|---|
| `uv run pytest -q` | 109 passed（unit / integration / differential / regression / mutation） |
| `uv run ruff check src tests tools` | 違反なし |
| `uv run mypy src`（strict） | 違反なし |
| `lmc validate --check-quotes`（4モデル） | 条文の引用はすべて固定原文と一致 |
| `lmc sources` | 固定原文13ファイルがマニフェストのハッシュと一致 |
| `lmc replay --strict reports/golden/*.json` | SAT の事例はすべて REPRODUCED |
| 差分テスト（具体評価器 対 SMT） | 6モデル×120入力（シード 20210301）、乱数式300件で全一致 |

## golden 結果（`reports/golden/`）

すべてのチェックが `expect` と一致する（`--ci`）。主なものは次のとおり。

| ファイル | チェック数 | 注目点 |
|---|---|---|
| `child-support-after-structural.json` | 30 | 網羅性・排他性・到達可能性・契約・金額の健全性（児童数ごとの上限を含む）・単調性（4種）がすべて成立。単調性のうち所得と養育費は1円刻みの形にし、補題10件を前提に加えて証明した |
| `child-support-before-structural.json` | 30 | `struct.reachability` が COUNTEREXAMPLE。改正前は `P.reduced`（施行令第6条の4の一部制限）が到達不能 |
| `child-support-after-temporal.json` | 7 | 適用するモデルの一意性。経過措置の請求期限の内と外、期限当日の事例、第2号の開始月、開始月が本則より遅くならないこと、施行日より前に始まらないこと |
| `child-support-amendment-controlled.json` | 11 | 改正効果の再現、減少なし、対照群の不変、所得範囲の限定、相殺の事例 |
| `child-support-amendment-historical.json` | 11 | controlled 専用の3件は UNSUPPORTED |
| `child-support-after-multi-child.json` | 6 | 第13条の2第4項（2人以上の手当額は1人の場合を下回らない）が扶養親族等の数の二つの解釈で成立。上限に達しない事例では2人で90円、1人で0円となる（COUNTEREXAMPLE、期待どおり）。3人とも子の加算がある場合の減額 14,250円は1人の場合の 18,740円より小さい（WITNESS） |
| `child-support-before-multi-child.json` | 6 | 改正前は全部停止のため上記の差が生じない。3人目の事例は VACUOUS（期待どおり） |
| `synthetic-*.json` | 15 | 別分野の合成モデルでも同じエンジンが動く。丸めによる単調性の逆転を検出 |

## 検証の過程で見つかったこと

| 発見 | 切り分け | 対応 |
|---|---|---|
| 改正前モデルで `P.reduced` が到達不能 | 法令の性質。MVP の領域では年金月額相当（最小 65,140円）が常に手当額 43,160円 を上回る。公式Q&Aの「これまでは…支給されませんでした」と整合 | 改正前・改正後のモデルごとの期待値として記録 |
| 対象月 `202100` を含む反例 | モデルの誤り（有効な年月の制約がなかった） | `dc.valid-target-month` を追加 |
| `temporal.transition-2-start` の反例 | 仮説の前提不足。附則第2号は「いずれか遅い日」の翌月なので、受給権の取得が遅ければ開始も遅れる | Q&Aの前提（年金を既に受けている）を仮説に明示 |
| `amendment.offset-full` の事例の雑所得が約143万円 | 外部入力の整合が制約されていない | 上限50万円でも相殺の事例があることを確認（OI-7） |
| `monotonic.support` がタイムアウト | エンジンの性能（実数と ToInt） | 丸めを整数除算に変換（OI-11） |
| 監護等児童を3人まで扱うと `monotonic.income` が300秒でも判定不能 | エンジンの性能（二つの写しの非線形な比較） | 1円刻みの形に直し、中間値の単調性を補題として先に証明して前提に加えた（OI-11、`docs/semantics.md` の補題） |
| ミューテーション `adjust-whole-pension` が検出されない | ミュータントの書き換え対象が児童別の式に変わり、モデルを変えていなかった | 年金全体額と比べる式に置き換え、モデルを変えないミュータントをエラーにした |
| ミューテーション `no-income-inclusion` が検出されない | チェック群の穴 | `amendment.income-includes-nontaxable` を追加 |
| `diff_domain` が片方だけの入力を自由変数として扱っていた | エンジンの誤り | 存在量化で扱うよう修正 |

## ミューテーション解析（`reports/mutation/summary.json`）

12件中11件を検出した。残る1件（`pension-round-floor`）は MVP の領域では結果が変わらない等価ミュータントである。改変したモデルは `kind: mutated` とし、実在する法令の結果とは混ぜない。

| ミュータント | 検出したチェック（例） |
|---|---|
| 一部停止の率を誤る | `amendment.decreased`、`amendment.unaffected` |
| 全部支給の限度の `<` を `<=` にする | `struct.exclusive`、`monotonic.*`、`payment.nonnegative` |
| 全部停止の限度額を誤る | `payment.partial-min` |
| 改正後も年金全体額で調整する | `amendment.new-eligible`、`amendment.official-difference`、`struct.reachability` |
| 里親委託の除外の上書きを落とす | `struct.coverage`、`struct.exclusive` |
| 経過措置の期限を誤る | `temporal.transition-deadline-out` |
| 経過措置の開始月を誤る | `temporal.transition-deadline-in`、`temporal.transition-not-before-enforcement` |
| 非課税年金を全員の所得に算入する | `amendment.income-only-for-dbp` |
| 非課税年金を所得に算入しない | `amendment.income-includes-nontaxable` |
| 父の生計同一要件を落とす | `amendment.unaffected`（間接的な検出） |
| 監護しない場合の規則を削除する | `struct.coverage` |

## 受け入れ条件

| 条件 | 状態 | 根拠 |
|---|---|---|
| 対象法令を指定時点の一次資料から取得し、対象時点と条文を確定した | 済 | `sources/manifest.json`、`docs/legal-scope.md`。同日施行の改正の選択は記録済み |
| 未対応条件・外部依存・仮定・入力領域を明記した | 済 | 各モデルの `assumptions` / `unsupported_cases` / `domain_constraints`（理由付き）、`docs/open-issues.md` |
| 受給資格・支給停止・併給調整・最終支給額を計算できる | 済（MVP の範囲） | `layers`（eligibility / income_restriction / obligor_restriction / pension_adjustment / start_rule）、`monthly_amount`、`payment_for_target_month` |
| 国民年金法モデルと児童扶養手当法モデルを明示的なデータ契約で合成する | 済 | `imports`（公開出力だけを参照）、`struct.contract` |
| 規則の意味・根拠・法令の時点・解釈を追跡できる | 済 | 全規則・定数・派生値に根拠ID。引用は自動照合。トレースに根拠を出力 |
| 独立した仮説で SAT / UNSAT / UNKNOWN を検証できる | 済 | `checks/` は別ファイル。UNKNOWN は `INCONCLUSIVE` として扱い、テストで確認 |
| 非空・網羅性・排他性・到達可能性を独立に検証できる | 済 | `struct.*` |
| 公式案内の2021年改正の効果を再現できる | 済 | `amendment.new-eligible`、`amendment.official-difference`、回帰テスト |
| 改正前後・対照群の比較、所得算定変更との相互作用を探索できる | 済 | `amendment.unaffected`、`amendment.offset*`（反実仮想モデル） |
| 適用するモデルの選択の境界と、経過措置の時間的な検証が動く | 済 | `temporal.unique-version`、`temporal.transition-*` |
| SAT の反例・事例をすべて具体評価器で再計算できる | 済 | 全結果に `replay: REPRODUCED`、`lmc replay --strict` |
| 合成モデルと規則の改変で、検証が失敗を検出する | 済 | `tests/integration/test_engine_checks.py`、ミューテーション解析 |
| モデルを差し替えて別の規則群を検証でき、エンジンに法令固有の判定がない | 済 | 合成モデル2種（給付調整・累進課税）を同じエンジンで処理 |
| CLI でオフライン実行・JSON 出力・再現ができる | 済 | `check` / `diff` / `replay` はネットワークを使わない |
| README・法的スコープ・限界・レビュー状況・テスト結果を記載した | 済 | README、`docs/` |

## 制限付きの項目

以下は「済」としたが、結論の確定に制限がある。

- 専門家レビューは受けていない（OI-15）。すべての実法の結果は `review_required: true` である。
- 子の加算の改定率は推論に依存する（OI-1）。公式額との一致で検算した。
- 所得計算は外部入力に依存する（OI-6、OI-7）。所得税法の公的年金等控除は未形式化である。
