"""Verify self-hosted <lang>.kkf catalogs and strict user-vs-developer UI text separation."""

from pathlib import Path

from keison.cli import main as cli_main
from keison.diagnostics import Diagnostic
from keison.evaluator import parse_kkf_with_diagnostics
from keison.i18n import LOCALES_DIR, load_catalog, render_diagnostic

SAMPLES = Path(__file__).parent.parent / "samples"


def test_all_locale_kkf_files_parse_cleanly_with_identical_keys() -> None:
    ja, _ = load_catalog("ja")
    en, _ = load_catalog("en")
    assert set(ja.keys()) == set(en.keys()), "ja.kkf and en.kkf must define identical keys"
    for path in sorted(LOCALES_DIR.glob("*.kkf")):
        data, diags, _ = parse_kkf_with_diagnostics(path.read_text(encoding="utf-8"))
        assert not [d for d in diags if d.severity == "ERROR"], f"{path.name} failed to parse: {diags}"
        assert isinstance(data, dict)
        for code, entry in data.items():
            assert "title" in entry and "help" in entry, f"{path.name}:{code} missing title/help"


def test_ui_text_hides_debug_metadata_by_default() -> None:
    diag = Diagnostic("ERROR", "E003", 3, 2, params={"key": "port", "tail": "80"}, debug_info="internal_parser_state=KEY")
    lines = ["┄ kkf: 0.3", "root", "  └ port 80"]

    user_out = render_diagnostic(diag, lines, lang="ja", filename="app.kkf", debug=False)
    assert "[debug]" not in user_out
    assert "internal_parser_state" not in user_out
    assert "help:" in user_out

    dev_out = render_diagnostic(diag, lines, lang="ja", filename="app.kkf", debug=True)
    assert "[debug]" in dev_out
    assert "code=E003" in dev_out
    assert "internal_parser_state=KEY" in dev_out


def test_cli_missing_file_never_leaks_python_traceback(capsys) -> None:
    rc = cli_main(["parse", "definitely_missing_file.kkf"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "Traceback" not in err
    assert "FileNotFoundError" not in err
    assert "見つかりません" in err
    assert "help:" in err


def test_cli_doc_and_diff_parse_errors_use_user_facing_diagnostics(capsys) -> None:
    bad = str(SAMPLES / "bad_lint_demo.kkf")
    assert cli_main(["doc", bad]) == 1
    err = capsys.readouterr().err
    # Must NOT leak raw internal error codes like E003@L4
    assert "E003@L" not in err
    assert "1行書きは禁止" in err
    assert "help:" in err


def test_cli_help_hides_developer_only_subcommands_and_debug_flag(capsys) -> None:
    try:
        cli_main(["--help"])
    except SystemExit:
        pass
    out = capsys.readouterr().out
    assert "check-locales" not in out
    assert "--debug" not in out
