"""Language-agnostic conformance suite runner (Tests as Data: valid/ and invalid/ fixtures)."""

import json
from pathlib import Path

import pytest

from keison import lint_kkf, parse_kkf
from keison.cli import main as cli_main
from keison.i18n import resolve_message

CONF_DIR = Path(__file__).parent / "conformance"
VALID_FILES = sorted((CONF_DIR / "valid").glob("*.kkf"))
INVALID_FILES = sorted((CONF_DIR / "invalid").glob("*.kkf"))


@pytest.mark.parametrize("kkf_path", VALID_FILES, ids=lambda p: p.name)
def test_valid_conformance(kkf_path: Path) -> None:
    expected = json.loads(kkf_path.with_suffix(".expected.json").read_text(encoding="utf-8"))
    actual = parse_kkf(kkf_path.read_text(encoding="utf-8"))
    assert actual == expected


@pytest.mark.parametrize("kkf_path", INVALID_FILES, ids=lambda p: p.name)
def test_invalid_conformance(kkf_path: Path) -> None:
    expected_code = kkf_path.with_suffix(".expected_code").read_text(encoding="utf-8").strip()
    diags = lint_kkf(kkf_path.read_text(encoding="utf-8"))
    error_codes = {d.code for d in diags if d.severity == "ERROR"}
    assert expected_code in error_codes, f"Expected {expected_code}, got {diags}"


def test_inline_value_emits_only_E003_not_duplicate_E004() -> None:
    src = '┄ kkf: 0.3\nroot\n  └ "名前" "x"\n'
    errors = [d for d in lint_kkf(src) if d.severity == "ERROR"]
    assert [d.code for d in errors] == ["E003"]


def test_nullable_warning_W007_enforces_one_glyph_one_meaning() -> None:
    bad = "┄ kkf: 0.3\nroot\n  └ nickname\n       └ ∅\n"
    good = "┄ kkf: 0.3\nroot\n  ╰ nickname\n       └ ∅\n"
    assert "W007" in {d.code for d in lint_kkf(bad)}
    assert "W007" not in {d.code for d in lint_kkf(good)}


def test_breaker_disables_reference_definition_inside_subtree() -> None:
    src = """\
┄ kkf: 0.3
root
  ├× disabled ──(DEAD)
  │    └ 1
  └ user ◀──(DEAD)
"""
    errors = {d.code for d in lint_kkf(src) if d.severity == "ERROR"}
    assert "E006_UNDEF" in errors


def test_scalar_parse_error_does_not_trigger_spurious_W007() -> None:
    src = "┄ kkf: 0.3\nroot\n  ├ country\n  │    └ no\n  └ oct\n       └ 010\n"
    diags = lint_kkf(src)
    codes = [d.code for d in diags]
    assert "E005_IMPLICIT" in codes
    assert "E005_OCTAL" in codes
    assert "W007" not in codes


@pytest.mark.parametrize("bad_num", ["00.5", "-01.2", "1_.5", "1._5", "1e_5", "1_e5", "1__0"])
def test_malformed_numbers_are_rejected(bad_num: str) -> None:
    src = f"┄ kkf: 0.3\nroot\n  └ n\n       └ {bad_num}\n"
    errors = [d for d in lint_kkf(src) if d.severity == "ERROR"]
    assert errors and errors[0].code in ("E005_NUMBER", "E005_OCTAL")


def test_valid_exponent_without_decimal_and_multi_hash_raw_string() -> None:
    src = '┄ kkf: 0.3\nroot\n  ├ exp\n  │    └ 1e5\n  └ raw\n       └ ##"contains "# safely"##\n'
    assert parse_kkf(src) == {"exp": 1e5, "raw": 'contains "# safely'}


def test_cli_global_flags_work_before_and_after_subcommand(tmp_path: Path, capsys) -> None:
    f = tmp_path / "bad.kkf"
    f.write_text('┄ kkf: 0.3\nroot\n  └ key "inline"\n', encoding="utf-8")

    assert cli_main(["lint", "--lang", "en", "--debug", str(f)]) == 1
    err_after = capsys.readouterr().err
    assert "Inline value" in err_after
    assert "[debug]" in err_after

    assert cli_main(["--lang", "en", "--debug", "lint", str(f)]) == 1
    err_before = capsys.readouterr().err
    assert "Inline value" in err_before
    assert "[debug]" in err_before


def test_diagnostics_are_sorted_by_line_and_column() -> None:
    src = "root\n  ├ first\n  │    └ no\n  ├ second\n  │    └ 1\n"
    diags = lint_kkf(src)
    positions = [(d.line, d.col) for d in diags]
    assert positions == sorted(positions)
    assert len(diags) >= 3


def test_w001_suppresses_cascading_w004_and_suggests_expected_branch() -> None:
    unclosed_obj = "┄ kkf: 0.3\nroot\n  ├ a\n  │    └ 1\n"
    obj_diags = lint_kkf(unclosed_obj)
    assert [d.code for d in obj_diags] == ["W001"]
    assert obj_diags[0].params["expected"] == "└"
    _, help_en, _ = resolve_message(obj_diags[0], lang="en")
    assert "'└'" in help_en

    unclosed_arr = "┄ kkf: 0.3\nroot\n  └ items\n       ╠══\n       ║    └ 1\n"
    arr_diags = lint_kkf(unclosed_arr)
    assert [d.code for d in arr_diags] == ["W001"]
    assert arr_diags[0].params["expected"] == "╚══"
    _, arr_help_ja, _ = resolve_message(arr_diags[0], lang="ja")
    assert "'╚══'" in arr_help_ja

    stray_pipe = "┄ kkf: 0.3\nroot\n  └ a\n  │    └ 1\n"
    assert [d.code for d in lint_kkf(stray_pipe)] == ["W004_EXTRA_PIPE"]
