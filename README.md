# Legal Model Checker

日本の法令の一部を、根拠条文を明示した形式モデルとして表現する。そのモデルとは別に書いた検証仮説（網羅性・排他性・到達可能性・単調性・改正前後の差分・時間的な適用関係など）を、SMT ソルバー（Z3）で検証する。

> これは研究・検証用のツールである。個別の受給可否や金額についての法律相談・行政判断を代替しない。結果は指定したモデル・入力領域・仮定の範囲での判定である。「法律のバグ」を機械的に認定するものではない。

最初の対象は**2021年3月施行の児童扶養手当と障害基礎年金の併給調整の見直し**である。

検証の説明ページ: https://imaimai17468.github.io/legal-model-checker/ （`tools/build_site.py` がモデルと `reports/golden/` から生成し、main への push のたびに `.github/workflows/pages.yml` が公開する）

## できること

- 法令の要件・例外・金額計算・経過措置を、JSON の型付き式 AST として書く（`models/`）。エンジン本体には法令固有の処理を置かない。
- モデルとは別ファイルの検証仮説（`checks/`）を、universal / existential / 網羅性 / 排他性 / 到達可能性 / 単調性 / 差分 / 適用するモデルの一意性 / データ契約として検証する。
- SAT で得た反例・事例はすべて具体評価器で再計算する。一致しなければ `ENGINE_MISMATCH` とする。
- 保存した結果は `lmc replay` でネットワークなしに再現できる。
- 根拠条文は e-Gov 法令API v2 から取得した対象時点の法令に固定し、SHA-256 で管理する。モデルが引用した条文が固定ファイルの本文と一致するかを自動で確かめる。

## セットアップ

Python 3.12 と [uv](https://docs.astral.sh/uv/) を使う。

```sh
uv sync
uv run lmc --help
```

依存関係は `uv.lock` で固定している（z3-solver 4.13.4.0、pydantic など）。開発用ツールは次のとおり。

| 用途 | ツール |
|---|---|
| テスト | pytest、hypothesis |
| lint | Ruff |
| 静的型検査 | mypy（strict） |
| スキーマ検査 | jsonschema |

## 使い方

```sh
# モデルと根拠の検証（引用が固定した原文に含まれるかも確認）
uv run lmc validate --check-quotes models/child-support/after-2021-03.json

# 固定した原文ファイルとマニフェストのハッシュ照合（オフライン）
uv run lmc sources

# 具体的な仮想事例の評価
uv run lmc eval models/child-support/after-2021-03.json \
  --input examples/child-support/case-dbp-mother.json --format json

# 独立した性質の検証
uv run lmc check models/child-support/after-2021-03.json --suite checks/child-support/structural.json
uv run lmc check models/child-support/after-2021-03.json --suite checks/child-support/temporal.json

# 改正前後の比較（controlled: 同じ仮想事実を両規則で評価。実際の過去の判定ではない）
uv run lmc diff models/child-support/before-2021-03.json models/child-support/after-2021-03.json \
  --suite checks/child-support/amendment.json --mode controlled --format json --output reports/amendment.json

# 保存した結果の再実行
uv run lmc replay reports/amendment.json
```

主なオプションは次のとおり。

| オプション | 意味 |
|---|---|
| `--timeout-ms` | ソルバーのタイムアウト |
| `--seed` | ソルバーの乱数シード |
| `--format human\|json` | 出力形式 |
| `--output` | JSON 結果の保存先 |
| `--smt2-dir` | 各問い合わせの SMT-LIB2 の出力先 |
| `--only` | 指定したチェックIDだけを実行 |
| `--ci` | `expect` と一致しなければ失敗にする |

原文の取得には次のコマンドを使う。ネットワークを使うのはこのコマンドだけである。

```sh
uv run lmc fetch --law-id 336AC0000000238 --as-of 2021-03-01 --snapshot after-2021-03 --group child-support
```

終了コードは次のとおり。

| コード | 意味 |
|---|---|
| 0 | 完了（`sat` だけでは異常としない） |
| 1 | `--ci` で期待値と不一致 |
| 2 | モデル・入力・使い方の誤り |
| 3 | `ENGINE_MISMATCH` |
| 4 | replay で再現できない |

## 結果の例

以下は指定した仮定の下での事例であり、法的判断ではない。

離婚した母が障害基礎年金2級（子の加算あり）を受け、児童1人を監護している合成事例（`examples/child-support/case-dbp-mother.json`）の計算結果は次のとおり。

| | 改正前（施行令第6条の4） | 改正後（施行令第6条の6） |
|---|---|---|
| 比較する年金の月額相当 | 1,006,600円÷12 → 83,880円 | 子の加算 224,900円÷12 → 18,740円 |
| 手当月額 | 0円（全部停止） | 43,160 − 18,740 = 24,420円 |

改正前後の差分探索（controlled）で得られた主な結果は次のとおり。

| チェック | 結果 | 内容 |
|---|---|---|
| `amendment.new-eligible` | WITNESS | 改正前0円・改正後支給の事例がある |
| `amendment.decreased` | NO_WITNESS | MVP の領域では、改正後に手当月額が減る事例はない |
| `amendment.offset` / `offset-full` | WITNESS | 非課税年金の所得算入により、併給調整の緩和の効果が弱まる事例、0円のまま相殺される事例がある（反実仮想モデルとの比較） |
| `amendment.unaffected` | PROPERTY_HOLDS | 障害基礎年金を受けない対照群では変化しない |
| `struct.reachability`（改正前） | COUNTEREXAMPLE | 改正前は年金月額相当が常に手当額を上回り、施行令第6条の4の一部制限は到達不能（公式Q&Aの説明と整合） |

監護等児童が複数の場合については、児童扶養手当法第13条の2第4項が政令に求める性質（監護等児童が2人以上の受給資格者の手当額が、1人の場合を下回らない）を検証した。結果は次のとおり。

| チェック | 結果 | 内容 |
|---|---|---|
| `multi.13-2-4` | PROPERTY_HOLDS | 監護等児童3人までの範囲で、改正後の施行令は第13条の2第4項の性質を満たす |
| `multi.13-2-4-margin` | COUNTEREXAMPLE | 2人の手当月額と1人の手当月額の差が100円未満（90円）になる事例がある |
| `multi.third-child-smaller-reduction` | WITNESS | 3人とも子の加算の対象のとき、子の加算による減額（14,250円）が1人の場合（18,740円）より小さい |

すべての結果と DoD の対応は [docs/results.md](docs/results.md) にある。

## ディレクトリ

```text
src/lmc/         エンジン（source / model / evaluator / solver / checks / diff / reporting / cli）
schemas/         model / check / result の JSON Schema
sources/         固定した法令 XML と manifest.json
models/          synthetic（合成）、pension（国民年金法）、child-support（児童扶養手当）
checks/          検証仮説（モデルとは別ファイル）
examples/        合成の入力事例（実在の人物ではない）
tests/           unit / integration / differential / regression / mutation
reports/golden/  再現可能な検証結果
tools/           モデル・仮説・説明ページの生成、golden とミューテーション解析の実行
docs/            意味論、法的スコープ、形式化の方法、限界、資料、未解決事項、結果
```

## テスト

```sh
uv run pytest -q              # 全テスト（ミューテーション解析を含む。約2分）
uv run pytest -q -m "not slow"
uv run ruff check src tests tools
uv run mypy src
./tools/run_golden.sh         # reports/golden の再生成
uv run python tools/run_mutations.py
```

## ドキュメント

- [意味論](docs/semantics.md)
- [法的スコープ](docs/legal-scope.md)
- [形式化の方法](docs/formalization-method.md)
- [限界](docs/limitations.md)
- [資料と利用条件](docs/sources.md)
- [未解決事項](docs/open-issues.md)
- [結果と受け入れ条件](docs/results.md)

## レビュー状況とライセンス

法制実務の専門家によるレビューは受けていない。`expert_reviewed` の根拠は0件で、すべての結果は `review_required: true` である。法律家や法制執務経験者のレビューを歓迎する。

コードのライセンスは [MIT](LICENSE) である。法令データ（`sources/`）と公式資料は MIT の対象外で、その利用条件は [docs/sources.md](docs/sources.md) に書いた。
