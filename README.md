# KEISON (`.kkf` / 罫線構造化フォーマット) v0.3 Workspace

**目に優しく、手に優しくない構造化フォーマット（KEISON / `.kkf`）** の Python パッケージ（`keison`）、CST 保持フォーマッタ、構造認識 `kkf diff`、多視点ビューア（物理配線 / ASCII / スクリーンリーダー向け Linear）、参照影響範囲トレーサ（`kkf trace`）、セルフホスト i18n（`<lang>.kkf`）、および形式検証・軽量モデル検査スイート一式です。

* コア実行（`parse` / `lint` / `fmt` / `diff` / `view` / `trace` / `doc`）は **外部依存ゼロ（Python 3.10+ 標準ライブラリのみ）** で動作します。
* CLI コマンドは `kkf` および `keison` の両方から呼び出せます。
* 検証スイート（`pytest`, `lark`, `hypothesis`, `z3-solver`）は `pyproject.toml` の `verify` グループに定義済みです。

## 動かし方（`uv` / `pip` 両対応）

### `uv` を使う場合（推奨）

```bash
uv sync --group verify
uv run pytest -v

# CLI コマンドの実行
uv run kkf parse samples/config.kkf
uv run kkf lint samples/bad_lint_demo.kkf
uv run kkf lint --lang en samples/bad_lint_demo.kkf
uv run kkf fmt samples/ci_pipeline.kkf        # コメント・保護線・参照・断線を保持したまま整形
uv run kkf fmt samples/sample.json            # JSON -> 正規 .kkf 変換
uv run kkf diff --fail-on-protected samples/diff_before.kkf samples/diff_after.kkf
uv run kkf view samples/ci_pipeline.kkf                 # 物理ジャンパ配線図（レーン再利用付き）
uv run kkf view --mode ascii samples/ci_pipeline.kkf    # レガシー端末向け ASCII モード
uv run kkf view --mode linear samples/ci_pipeline.kkf   # スクリーンリーダー向けフラット表示
uv run kkf view --from-json samples/sample.json         # 既存 JSON をそのまま回路図ビューで閲覧
uv run kkf trace samples/ci_pipeline.kkf --label IMG    # 参照の影響範囲（ファンアウト）をトレース
uv run kkf doc samples/ci_pipeline.kkf                  # Markdown 設定リファレンス生成
```

### 標準の `pip` を使う場合

```bash
pip install -e ".[verify]"
pytest -v
kkf lint samples/bad_lint_demo.kkf
```

## Git で `kkf diff` を使う設定

同梱の `.gitattributes`（`*.kkf diff=kkf`）に加え、リポジトリで以下を 1 回実行すると、`git diff` が縦線ノイズゼロの構造 diff になります。

```bash
git config diff.kkf.command "kkf diff"
```

## ディレクトリ構成

* `pyproject.toml` — パッケージ名 `keison`、`kkf` / `keison` CLI エントリポイント、`verify` 依存グループ
* `SPEC.md` — KEISON (`.kkf`) v0.3 仕様書
* `grammar/kkf.lark` — 実装と同期した Lark Earley 曖昧性検証用の形式文法
* `src/keison/` — 本体パッケージ（`lexer`, `cst`, `parser`, `evaluator`, `formatter`, `diff`, `view`, `doc`, `linter`, `diagnostics`, `i18n`, `cli`, `locales/{ja,en}.kkf`）
* `tests/` — 適合テスト（`conformance/`）、CST 保持フォーマッタ・UI 境界・`diff`・`view`/`trace`/`doc`・`Hypothesis` プロパティテスト・`Lark` 曖昧性検証・`Z3` 検証・軽量モデル検査（FSM / 縦線総当たり）
* `samples/` — 動作確認用サンプル集（`.kkf` / `.json`）
* `test-scripts/python/run_all.py` — ローカル検証実行用ラッパー
