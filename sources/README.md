# sources

e-Gov 法令API v2 から取得した法令 XML を、対象時点ごとに固定して置く。

- `manifest.json`: 各ファイルの法令履歴ID・施行日・取得日時・URL・SHA-256
- `child-support/before-2021-03/`: 2021-02-28 時点で施行されていた法令
- `child-support/after-2021-03/`: 2021-03-01 時点で施行されていた法令
- `child-support/transitional-income-2019/`: 令和元年所得に適用される改正前の児童扶養手当法施行令（附則の「なお従前の例」）

これらのファイルを手で編集しない。取得し直すときは `lmc fetch` を使い、`lmc sources` でハッシュを照合する。出典は e-Gov 法令検索（https://laws.e-gov.go.jp/）。利用条件は `docs/sources.md` を参照。
