"""Diagnostic rendering: caret alignment across full-width characters and tabs."""

from keison.diagnostics import Diagnostic
from keison.i18n import render_diagnostic
from keison.lexer import display_width


def _caret_line(rendered: str) -> str:
    return next(line for line in rendered.splitlines() if line.rstrip().endswith("^"))


def test_caret_aligns_after_full_width_characters() -> None:
    src = '  ├ "名前" 1'
    col = src.index("1")
    rendered = render_diagnostic(Diagnostic("ERROR", "E003", 1, col), [src], lang="en")
    src_line = next(line for line in rendered.splitlines() if "|" in line and "名前" in line)
    caret = _caret_line(rendered)
    assert display_width(caret[: caret.index("^")]) == display_width(src_line[: src_line.rindex("1")])


def test_caret_ascii_unchanged() -> None:
    src = "  ├ key 1"
    rendered = render_diagnostic(Diagnostic("ERROR", "E003", 1, 8), [src], lang="en")
    assert _caret_line(rendered) == "       | " + " " * 8 + "^"


def test_caret_keeps_tabs() -> None:
    src = "\t├ key"
    rendered = render_diagnostic(Diagnostic("ERROR", "E001_TAB", 1, 1), [src], lang="en")
    assert _caret_line(rendered) == "       | \t^"
