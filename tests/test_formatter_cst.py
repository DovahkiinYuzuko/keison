"""Behavioral tests for lossless CST-preserving `kkf fmt`."""

import io
from pathlib import Path

from keison import format_kkf_cst, lint_kkf, parse_kkf
from keison.cli import main as cli_main

SAMPLES = Path(__file__).parent.parent / "samples"


def test_cst_formatter_preserves_comments_docbox_protected_refs_and_breakers() -> None:
    src = (SAMPLES / "ci_pipeline.kkf").read_text(encoding="utf-8")
    formatted = format_kkf_cst(src)

    # All rich KKF constructs must survive formatting intact
    assert "╭┄┄┄" in formatted
    assert "┆ CI パイプライン定義" in formatted
    assert "├┄ 全ジョブ共通のコンテナイメージ" in formatted
    assert "┣ deploy_secret" in formatted
    assert "──(IMG)" in formatted
    assert "◀──(IMG)" in formatted
    assert "├× debug_shell" in formatted
    assert "╰ dry_run_tag" in formatted
    assert "┌───" in formatted

    # Semantic equivalence & idempotence
    assert parse_kkf(formatted) == parse_kkf(src)
    assert format_kkf_cst(formatted) == formatted


def test_cst_formatter_repairs_unclosed_branch_and_broken_pipes() -> None:
    messy = """\
┄ kkf: 0.3
┄ schema: ./app.schema.json
root
  ├ a ┄┄ keep me
       └ 1
  ├ b
  │    └ 2
"""
    assert {d.code for d in lint_kkf(messy)} == {"W001", "W004_MISSING_PIPE"}

    fixed = format_kkf_cst(messy)
    assert "┄ schema: ./app.schema.json" in fixed
    assert "┄┄ keep me" in fixed
    assert lint_kkf(fixed) == []
    assert parse_kkf(fixed) == {"a": 1, "b": 2}


def test_cli_fmt_supports_stdin_for_both_kkf_and_json(monkeypatch, capsys) -> None:
    kkf_in = "┄ kkf: 0.3\nroot\n  ┣ secret\n  ┃    └ 1\n"
    monkeypatch.setattr("sys.stdin", io.StringIO(kkf_in))
    assert cli_main(["fmt", "-"]) == 0
    out = capsys.readouterr().out
    assert "┗ secret" in out

    monkeypatch.setattr("sys.stdin", io.StringIO('{"port": 443}'))
    assert cli_main(["fmt", "--from-json", "-"]) == 0
    out_json = capsys.readouterr().out
    assert "┄ kkf: 1.0" in out_json
    assert "443" in out_json
