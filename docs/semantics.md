# 意味論

## モデル

モデルは JSON で書かれた型付き式 AST である。構造は `schemas/model.schema.json` に定め、型・単位・参照・循環・根拠は `lmc validate` が検査する。エンジン本体には特定の法令の閾値・金額・条件を一切置かない。

| 要素 | 意味 |
|---|---|
| `inputs` | 事実 `x`。型は Bool / Int / Enum。単位、範囲、由来（`formal` / `external_fact` / `assumption`）、根拠を持つ |
| `constants` | 法定の値。Rational は分数で厳密に表し、浮動小数点は使わない |
| `domain_constraints` | 入力領域 `D_v(x)`。入力だけを参照でき、理由（`reason`）が必須 |
| `derived` | 派生値。依存関係はトポロジカル順序で評価し、循環はエラー |
| `layers` と `rules` | 法的効果のレイヤー。下記 |
| `imports` | 別モデルの合成（データ契約）。下記 |

### レイヤーと規則

各規則は `when`（条件）が成り立つと、レイヤーに値を与える。例外関係は `overrides` で明示する。規則の順番から優先関係を推測することはない。

- 適用可能な規則: `when` が真である規則
- 有効な規則: 適用可能で、かつそれを上書きする適用可能な規則がないもの
- レイヤーの値: 有効な規則の値が1種類ならその値になる。0種類なら `__NONE__`（網羅性の欠落）、2種類以上なら `__CONFLICT__`（排他性の違反）

「その他」を表す機械的な `else` 規則は置かない。網羅性は `coverage` チェックで独立に検証する。

### 数値

| 演算 | 意味 |
|---|---|
| Int 同士の `div` | 床除算。除数は正の定数に限るので、SMT-LIB のユークリッド除算と一致する |
| `mod` | 正の除数に対する非負の剰余 |
| Rational の `div` | 厳密な除算 |
| `round(x, step, floor)` | `step·⌊x/step⌋` |
| `round(x, step, ceil)` | `step·⌈x/step⌉` |
| `round(x, step, half_up)` | `step·⌊x/step + 1/2⌋`（ちょうど半分のときは正の無限大の方向に丸める） |
| `mul` | 線形に限る。非定数の因子は1つまで |
| `reunit` | 単位の変換（例: 年額→月額）。理由（`reason`）が必須 |

単位の異なる値の加減算や比較はエラーになる。根拠なしに「×12」で月額と年額を変換することを、型検査の段階で防ぐためである。

## 検証の意味

| 記号 | 意味 |
|---|---|
| `D_v(x)` | 入力の範囲・Enum の値・ドメイン制約 |
| `R_v(x, y)` | 派生値とレイヤーの定義。総関数として与える |
| `A(x)` | チェックの追加前提（`assume`） |
| `P(x, y)` | 性質（`property`） |

| check_type | ソルバーへの問い | sat のとき | unsat のとき |
|---|---|---|---|
| `universal` | `D ∧ A ∧ R ∧ ¬P` | `COUNTEREXAMPLE` | `PROPERTY_HOLDS` |
| `existential` / `domain_nonempty` | `D ∧ A ∧ R ∧ P` | `WITNESS` | `NO_WITNESS` |
| `coverage` | レイヤーごとに `D ∧ A ∧ R ∧ layer = __NONE__` | `COUNTEREXAMPLE` | `PROPERTY_HOLDS` |
| `exclusive` | レイヤーごとに `… ∧ layer = __CONFLICT__` | `COUNTEREXAMPLE` | `PROPERTY_HOLDS` |
| `reachability` | 規則ごとに `D ∧ A ∧ R ∧ effective(r)` | 規則に `WITNESS` | 規則に `NO_WITNESS`。全体は `COUNTEREXAMPLE` |
| `monotonic` | 同じモデルの2つのコピー a, b。`vary` 以外の入力を等しくし、`… ∧ ¬P` | `COUNTEREXAMPLE` | `PROPERTY_HOLDS` |
| `contract` | import 先の入力条件ごとに `D ∧ R ∧ ¬obligation` | `COUNTEREXAMPLE` | `PROPERTY_HOLDS` |
| `version_unique` | 暦上有効な日付 d で、d を施行期間に含むモデルの数が1でない | `COUNTEREXAMPLE`（日付を示す） | `PROPERTY_HOLDS` |
| `diff_universal` / `diff_existential` | 複数モデルを共有入力で合成する（下記） | universal / existential と同じ | 同左 |
| `diff_domain` | `D_a(x) ∧ ¬∃y. D_b(x, y)`。y は b だけが持つ入力 | 差がある | 差がない |

どの問いでも、先に `D ∧ A` の充足可能性を調べる。unsat なら `VACUOUS` と報告し、空虚な成立を成功として扱わない。ソルバーが `unknown` を返したとき（タイムアウトを含む）は `INCONCLUSIVE` とし、成功として扱わない。

`monotonic` で等しくするのは入力だけである。派生値は固定しないので、相関する派生値は `vary` の入力に応じて変化する。

`unsat` は、指定したモデル・仮定・範囲の中での判定にすぎない。法令そのものの正しさを証明するものではない。得られた事例は一例であり、最小であるとは限らない。

### 補題

チェックに `lemmas` を書くと、同じ検証仮説ファイルの中で先に証明された補題の性質を、本題の前提に加える。補題として使えるのは、本題と種類・変化させる入力（`vary`）・前提（`assume`）・モデルが同じチェックだけである。同じ実行の中で `PROPERTY_HOLDS` になった補題だけを加え、成り立たなかった補題と判定できなかった補題は加えない。補題は本題と同じ入力領域と前提の上で証明されているので、加えても本題の結論は変わらない。使った補題とその結果は、結果の `lemmas` に記録する。

変化させる入力が整数のとき、単調性は「1増やしたときに増えない（減らない）」をすべての値で示せば、推移律により任意の増加について成り立つ（整数上の帰納法）。問いが重い場合は、この形に言い換えて補題と組み合わせる。

## 再実行（ENGINE_MISMATCH）

SAT で得たすべての解（ソルバーが返すモデル）について、次を行う。

1. 入力値を取り出し、具体評価器で再計算する。
2. すべての派生値とレイヤーの値が SMT の値と一致すること、ドメイン制約を満たすこと、`A` と `P` の真偽が報告内容と一致することを確かめる。
3. 1つでも食い違えば `ENGINE_MISMATCH` とし、CLI は終了コード 3 を返す。

`lmc replay` は保存した結果を、ネットワークなしで同じ手順で再実行する。モデルのハッシュが変わっていれば `MODEL_CHANGED` と報告し、`--strict` を付けたときは失敗扱いにする。

## 差分（diff）

名前・型・単位・Enum の値が同じ入力は、全モデルで1つのソルバー変数を共有する。一方のモデルにしかない入力は共有せず、結果の `unshared_inputs` に記録する。

| 比較モード | 意味 |
|---|---|
| `controlled` | 同じ仮想事実（判定対象月も同じ）を各規則で評価する。施行期間は無視する。実際の過去の判定ではない |
| `historical` | `judgment_input` を共有せず、各モデルのコピーをそれぞれの施行期間に制約する。比べる月が違うため、改正以外の時間変化（年齢到達など）も差に含まれる |

チェックに `comparison_modes` を書くと、それ以外のモードでは `UNSUPPORTED` を返す。

suite の `controlled_constants_from` を指定すると、controlled モードで基準のパラメータ（定数）を揃える。上書きした定数は結果に記録する。

## 合成（imports）とデータ契約

- import 先のモデルの記号は `alias.` を接頭辞として展開される。
- 参照できるのは import 先の `outputs` に列挙された公開出力だけである。
- import 先の入力はすべて呼び出し側の式で束縛しなければならない（型・単位が一致すること）。
- import 先の入力範囲・Enum・ドメイン制約は仮定せず、契約の義務として `contract` チェックで呼び出し側の領域から導かれることを検証する。
