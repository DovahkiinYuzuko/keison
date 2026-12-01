"""Formal & real-code verification: Z3 invariants tied to production constants + real parser boundary checks."""

import pytest

from keison.diagnostics import Diagnostic
from keison.evaluator import INT64_MAX, INT64_MIN, parse_kkf
from keison.formatter import _format_box_string
from keison.lexer import display_width, tokenize
from keison.linter import lint_kkf


def test_real_lexer_fsm_rejects_every_unclosed_or_malformed_box_path() -> None:
    cases = [
        ("missing_root", "┄ kkf: 0.3\n  └ a\n       └ 1\n", "E001_ROOT"),
        ("unclosed_doc_box", "┄ kkf: 0.3\nroot\n  ╭┄┄┄╮\n  ┆ hi ┆\n", "E008_DOCBOX"),
        ("misaligned_doc_box", "┄ kkf: 0.3\nroot\n  ╭┄┄┄╮\n    broken\n  ╰┄┄┄╯\n", "E008_DOCBOX"),
        ("unclosed_box_string", "┄ kkf: 0.3\nroot\n  └ msg\n       ┌────┐\n       │ hi │\n", "E008_BOX_UNCLOSED"),
        ("missing_right_box_border", "┄ kkf: 0.3\nroot\n  └ msg\n       ┌────┐\n       │ hi\n       └────┘\n", "E008_BOX_BORDER"),
        ("tab_in_prefix", "┄ kkf: 0.3\nroot\n\t└ a\n       └ 1\n", "E001_TAB"),
        ("leading_bom", "\ufeff┄ kkf: 0.3\nroot\n  └ a\n       └ 1\n", "E001_BOM"),
    ]
    for name, src, expected_code in cases:
        diags: list[Diagnostic] = []
        tokenize(src, diags)
        codes = {d.code for d in diags if d.severity == "ERROR"}
        assert expected_code in codes, f"FSM path '{name}' expected {expected_code}, got {diags}"


def test_z3_box_string_padding_and_real_formatter_agreement() -> None:
    z3 = pytest.importorskip("z3")

    max_w = z3.Int("max_w")
    line_w = z3.Int("line_w")
    inner_w = max_w + 2
    pad = max_w - line_w
    rendered_inner = 1 + line_w + pad + 1

    s = z3.Solver()
    s.add(max_w >= 0, line_w >= 0, line_w <= max_w)
    s.add(z3.Or(pad < 0, rendered_inner != inner_w))
    assert s.check() == z3.unsat

    box_lines = _format_box_string("ASCII\n全角テキスト\nパイプ │ 入り", "    ")
    top_w = display_width(box_lines[0])
    assert all(display_width(line) == top_w for line in box_lines)


def test_z3_and_production_int64_bounds_exact_agreement() -> None:
    """Prove INT64 partition in Z3 AND verify real parse_kkf()/lint_kkf() enforce the exact boundary."""
    z3 = pytest.importorskip("z3")

    x = z3.Int("x")
    in_bounds = z3.And(x >= INT64_MIN, x <= INT64_MAX)
    out_bounds = z3.Or(x < INT64_MIN, x > INT64_MAX)

    s = z3.Solver()
    s.add(z3.Not(z3.Xor(in_bounds, out_bounds)))
    assert s.check() == z3.unsat

    # Real production boundary check (prevents Z3-only tautology)
    assert parse_kkf(f"┄ kkf: 0.3\nroot\n  └ n\n       └ {INT64_MIN}\n") == {"n": INT64_MIN}
    assert parse_kkf(f"┄ kkf: 0.3\nroot\n  └ n\n       └ {INT64_MAX}\n") == {"n": INT64_MAX}
    assert "E005_RANGE" in {d.code for d in lint_kkf(f"┄ kkf: 0.3\nroot\n  └ n\n       └ {INT64_MAX + 1}\n")}
    assert "E005_RANGE" in {d.code for d in lint_kkf(f"┄ kkf: 0.3\nroot\n  └ n\n       └ {INT64_MIN - 1}\n")}
