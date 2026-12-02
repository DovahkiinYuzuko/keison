# KEISON (`.kkf` / KEISON Kouzouka Format) v1.0.0

**目に優しく、手に優しくない構造化フォーマット（KEISON / `.kkf`）** の Python 3.10+ 製パーサおよびツールチェーンです。名前は「**罫線** ＋ J**SON**」に由来し、拡張子 `.kkf` は **KEISON Kouzouka Format** を表します。`.kkf` ファイルまたは既存の JSON を入力に取り、厳格評価した JSON・正規化 `.kkf`・構造 diff・物理配線ビュー・Markdown 設定リファレンスを出力します。コア実行は外部依存ゼロ（Python 標準ライブラリのみ）で動作します。

![screenshot.sample](./assets/screenshot.png)

言語文法・値域制約・全診断コードの厳密な契約は [SPEC.md](SPEC.md) に分離しています。

## 目次

- [なぜ罫線フォーマットなのか](#なぜ罫線フォーマットなのか)
- [最短で動かす](#最短で動かす)
- [3つの機能領域](#3つの機能領域)
- [向いている場面と割り切っている制約](#向いている場面と割り切っている制約)
- [Git 連携と Python API](#git-連携と-python-api)
- [CLI リファレンス](#cli-リファレンス)
- [検証スイートとリポジトリ構成](#検証スイートとリポジトリ構成)

## なぜ罫線フォーマットなのか

きっかけは「`tree /f` の出力にはみんな慣れているし、あの見た目をそのまま設定ファイルにしたら視認性は抜群なのでは」という発想です。読む人間にはとことん優しいのに、手で書く人間にはまったく優しくない——そんな割り切りから生まれました。

設定ファイルで広く使われる YAML や JSON には、レビュー時に見落としやすい罠があります。

- **インデント迷子と暗黙の型変換**: 空白の数だけで階層を表す形式では深いネストの対応関係が追いにくく、`no` や `010` が意図せず真偽値や 8 進数として解釈される事故が起きます。
- **参照の影響範囲が見えない**: 共通値を参照している箇所がファイル後半に散らばっていると、1 箇所の書き換えでどこまで波及するか目視で追い切れません。
- **変更禁止の意図がデータに乗らない**: 「本番トークンはうっかり触らないでほしい」という意図はコメントに書くしかなく、CI で機械的に検知できません。

KEISON は実線の種類だけでデータ・配列・変更保護（`┣`）・null 許容（`╭`）・コメント（`┄`）・断線（`×`）を区別し、参照（`──(LABEL)` / `◀──(LABEL)`）は物理配線として可視化します。手書きのしやすさは割り切り、編集後の罫線修復や JSON からの変換をフォーマッタに任せる設計です。

## 最短で動かす

Python 3.10+ と標準の `pip` があればそのまま動作します（CLI コマンドは `kkf` と `keison` のどちらでも呼び出せます）。

```bash
pip install -e .
kkf parse samples/config.kkf   # .kkf を厳格評価し JSON を標準出力へ展開
```

`kkf parse` は非有限浮動小数点（`#inf` / `#-inf` / `#nan`）も含め、厳格な JSON 互換トークンへ変換して出力します。

```bash
# 物理ジャンパ配線図で参照のつながりを確認する
kkf view samples/ci_pipeline.kkf

# 2 ファイル間の意味的な差分を縦線ノイズなしで比較する
kkf diff --fail-on-protected samples/diff_before.kkf samples/diff_after.kkf
```

期待出力（`kkf diff`）:

```text
root
  ├ [~] prod_port ┄┄ [PROTECTED]
  │    ├ - 443
  │    └ + 8443
  ├ [+] allowed_ports.[0]
  │    └ + 22
  └ [+] metrics
       └ + true
```

`--fail-on-protected` を付けた場合、太線（`┣`/`┗`）配下の変更・追加・削除を 1 件でも検知すると標準エラーへ対象パスを出力し、終了コード `1` で終了します。

<details>
<summary>検証スイート込みで導入する場合 / uv を使う場合</summary>

検証スイート（`pytest`, `lark`, `hypothesis`, `z3-solver`）を含めて入れる場合:

```bash
pip install -e ".[verify]"
pytest -v
```

`uv` を使う場合:

```bash
uv sync --group verify
uv run pytest -v
uv run kkf view samples/ci_pipeline.kkf
```

</details>

## 3つの機能領域

### 1. 読む・影響範囲を追う（`view` / `trace` / `doc`）

Unicode 罫線が崩れる環境や支援技術にも対応するため、ビューアは 3 つの表示モードを持ちます。既存の JSON ファイルを変換せず直接投影することもできます。

```bash
kkf view samples/ci_pipeline.kkf                 # 物理ジャンパ配線図（レーン再利用付き）
kkf view --mode ascii samples/ci_pipeline.kkf    # レガシー端末向け ASCII 表示
kkf view --mode linear samples/ci_pipeline.kkf   # スクリーンリーダー向けフラット表示
kkf view --from-json samples/sample.json         # 既存 JSON を回路図ビューで閲覧
```

`kkf trace` は `──(LABEL)` 定義からすべての参照元をたどり、影響範囲（ファンアウト）をツリー表示します。`kkf doc` はキー・型・保護指定・Nullable 指定・コメントを抽出し、Markdown の設定リファレンス表を生成します。

```bash
kkf trace samples/ci_pipeline.kkf --label IMG
# root
#   └ (IMG) ── defaults.image (L8) [fanout: 2]
#        ├ ◀── test_job.image (L18)
#        └ ◀── release_job.image (L26)

kkf doc samples/ci_pipeline.kkf
```

### 2. 整える・変更から守る（`fmt` / `diff`）

`kkf fmt` は具象構文木（CST）を保持したまま整形します。点線コメント・Doc Box・保護線（`┣`/`┗`）・Nullable（`╭`/`╰`）・断線（`×`）・参照・Box String を失わずに、崩れた縦線と末尾枝だけを正規化します。拡張子 `.json` または `--from-json` を渡すと、JSON オブジェクトから正規 `.kkf` へ変換します。

```bash
kkf fmt samples/ci_pipeline.kkf   # CST を保持したまま罫線・縦線を再配線
kkf fmt samples/sample.json       # JSON -> 正規 .kkf 変換
```

`kkf diff` は行単位ではなく評価後のデータ構造で差分を計算するため、要素の追加・削除に伴う縦線の変化が差分ノイズになりません。配列比較は既定で LCS（最長共通部分列）を用い、比較対象の配列のいずれかが 200 要素を超える場合（または `--index-diff` 指定時）はインデックス比較へ切り替わります。

### 3. 厳格に検証する（`lint` / `parse`）

`kkf lint` は構文エラー・値域違反・縦線や末尾枝の不整合・非 Nullable キーへの `∅` 混入などをまとめて報告します。診断メッセージ自体も `src/keison/locales/{ja,en}.kkf` でセルフホストしており、`--lang en` で英語出力、`--json` で機械可読な JSON 配列へ切り替えられます。

```bash
kkf lint samples/bad_lint_demo.kkf
kkf lint --lang en --json samples/bad_lint_demo.kkf
```

## 向いている場面と割り切っている制約

KEISON は汎用データ交換フォーマットではなく、人間が設定を読んでレビューする用途に特化しています。

| 制約の事実 | 設計上のトレードオフ理由 | 対処法・代替案 |
| :--- | :--- | :--- |
| **手書きでの新規作成・大幅編集に手間がかかる** | 1 行書きを全面禁止し、Unicode 罫線と縦線の整合を求めることで、レビュー時の視覚的な明瞭さを優先しているため。 | JSON で素案を作って `kkf fmt` で変換するか、テキスト編集後に `kkf fmt` で縦線・末尾枝を自動修復する。 |
| **非等幅フォントや一部端末では罫線がずれる** | 2 次元ツリーと右側のジャンパ配線を等幅グリッド上の Unicode 罫線で表現しているため。 | レガシー端末では `kkf view --mode ascii`、スクリーンリーダーや幅制約のある環境では `--mode linear` を使う。 |
| **大規模データ交換やストリーミング処理には向かない** | 参照展開の暴走とスタック枯渇を防ぐため、ネスト深度 64 階層・展開ノード数 10,000 を上限とし、文書全体をメモリ上でツリー評価しているため。 | CI 定義・インフラ設定・アプリ設定ファイルなど人がレビューする小〜中規模データに使い、大容量データ転送には JSON や NDJSON を使う。 |

## Git 連携と Python API

### Git で構造 diff を使う

同梱の `.gitattributes`（`*.kkf diff=kkf`）と合わせてリポジトリで次のコマンドを 1 回実行すると、`git diff` が縦線ノイズゼロの構造 diff になります。

```bash
git config diff.kkf.command "kkf diff"
```

### Python API から使う

Python コードから直接パース・整形・差分比較・ビュー生成を呼び出せます。構文・評価エラー時は `KkfError`（`diagnostics` 属性に `Diagnostic` 一覧を保持）を送出します。

```python
from keison import parse_kkf, lint_kkf, format_kkf, render_view

source = """\
┄ kkf: 1.0
root
  ┣ prod_port
  ┃    └ 443
  └ debug
       └ false
"""

data = parse_kkf(source)          # {"prod_port": 443, "debug": False}
diagnostics = lint_kkf(source)    # ERROR / WARN の Diagnostic リスト
formatted = format_kkf(data)      # Python dict -> 正規 .kkf 文字列
ascii_tree = render_view(source, mode="ascii")
```

公開関数一覧: `parse_kkf`、`lint_kkf`、`format_kkf`、`format_kkf_cst`（`format_cst`）、`diff_kkf`、`diff_values`、`render_diff_tree`、`render_view`（`render_wired_view` / `render_ascii_view` / `render_linear_view`）、`trace_references`、`render_trace_tree`、`extract_doc_rows`、`render_doc_markdown`。

## CLI リファレンス

すべてのサブコマンドで、標準入力からの読み込み（ファイルパスに `-` を指定）と共通オプション `--lang {ja,en}`（既定 `ja`）・`--json`（対応サブコマンドで JSON 出力）を利用できます。

| サブコマンド | 構文 | 主な固有オプション | 終了コード |
| :--- | :--- | :--- | :--- |
| `parse` | `kkf parse <file\|->` | なし | `0`: 成功 / `1`: 読込・構文エラー |
| `lint` | `kkf lint <file\|->` | `--json`（診断一覧を JSON 出力） | `0`: ERROR なし（WARN のみ含む） / `1`: ERROR あり |
| `fmt` | `kkf fmt <file\|->` | `--from-json`（標準入力等を JSON として変換） | `0`: 成功 / `1`: 入力・構文エラー |
| `diff` | `kkf diff <before> <after>` | `--index-diff`、`--fail-on-protected`、`--json`（Git 外部 diff の 7 引数形式にも対応） | `0`: 成功 / `1`: エラーまたは保護項目変更検知 / `2`: 引数個数不正 |
| `view` | `kkf view <file\|->` | `--mode {wired,ascii,linear}`（既定 `wired`）、`--from-json` | `0`: 成功 / `1`: 入力・構文エラー |
| `trace` | `kkf trace <file\|->` | `--label <LABEL>`（特定ラベルのみ抽出）、`--json` | `0`: 成功 / `1`: エラーまたは指定ラベル未定義 |
| `doc` | `kkf doc <file\|->` | なし | `0`: 成功 / `1`: 入力・構文エラー |

## 検証スイートとリポジトリ構成

検証用依存（`pip install -e ".[verify]"`）を導入した状態で、適合テスト・形式文法検証・プロパティテスト・モデル検査を一括追試できます。

```bash
pytest -v
# またはローカル実行ラッパーを使う場合
python3 test-scripts/python/run_all.py
```

検証スイート（`verify` 依存グループ）では、適合テスト（`tests/conformance/`）に加え、実装と同期した `grammar/kkf.lark` に対する Lark Earley 曖昧性検証、`Hypothesis` によるプロパティテスト、`Z3` ソルバによる制約検証、および FSM・縦線総当たりの軽量モデル検査を実行します。

<details>
<summary>リポジトリ構成一覧</summary>

| パス | 役割 |
| :--- | :--- |
| `SPEC.md` | KEISON (`.kkf`) v1.0.0 正規仕様書（構文・型・値域・診断コード・CST 契約） |
| `grammar/kkf.lark` | 実装と同期した Lark Earley 曖昧性検証用の形式文法 |
| `pyproject.toml` | パッケージ定義（`keison`）、`kkf` / `keison` エントリポイント、`verify` 依存グループ |
| `src/keison/` | 本体パッケージ（`lexer`, `cst`, `parser`, `evaluator`, `formatter`, `diff`, `view`, `doc`, `linter`, `diagnostics`, `i18n`, `cli`, `locales/{ja,en}.kkf`） |
| `tests/` | 適合テスト、CST 保持・UI 境界・`diff`・`view`/`trace`/`doc`・`Hypothesis`・`Lark`・`Z3`・軽量モデル検査スイート |
| `samples/` | 動作確認用サンプル集（`.kkf` / `.json`） |
| `test-scripts/python/run_all.py` | ローカル検証実行用ラッパー |

</details>

## LICENSE

[MIT](./LICENSE.MIT)
