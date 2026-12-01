"""Lightweight Model Checking (exhaustive state x event exploration) for KEISON Lexer & Parser.

Follows the testing-governor lightweight model checking practice: exhaustively tests real production
transitions without external model checkers and proves 0 forbidden states / 0 crashes.
"""

from itertools import product

from keison.diagnostics import Diagnostic
from keison.lexer import tokenize
from keison.linter import lint_kkf


def test_exhaustive_lexer_fsm_transitions_never_crash_and_flag_invalid_closures() -> None:
    """Exhaustively explore all combinations of (start_state, mid_line, end_line) on real tokenize()."""
    openers = [
        ("docbox_valid", "  ╭┄┄┄┄╮"),
        ("docbox_no_corner", "  ╭┄┄┄┄"),
        ("box_valid", "  └ msg\n       ┌────┐"),
        ("normal_key", "  ├ key"),
    ]
    mids = [
        ("doc_body", "  ┆ body ┆"),
        ("box_body", "       │ hi │"),
        ("box_missing_right", "       │ hi"),
        ("blank", ""),
        ("tab", "\t  └ 1"),
        ("normal_val", "  │    └ 1"),
    ]
    closers = [
        ("doc_close", "  ╰┄┄┄┄╯"),
        ("box_close", "       └────┘"),
        ("eof", ""),
        ("trailing_key", "  └ next\n       └ 2"),
    ]

    total_transitions = 0
    for (o_name, o_src), (m_name, m_src), (c_name, c_src) in product(openers, mids, closers):
        total_transitions += 1
        src = "\n".join(part for part in ("┄ kkf: 0.3", "root", o_src, m_src, c_src) if part != "") + "\n"
        diags: list[Diagnostic] = []
        tokenize(src, diags)
        codes = {d.code for d in diags if d.severity == "ERROR"}

        # Invariant 1: docbox without closing ╰┄...╯ must emit E008_DOCBOX
        if o_name.startswith("docbox") and c_name != "doc_close":
            assert "E008_DOCBOX" in codes, f"Missing E008_DOCBOX on {(o_name, m_name, c_name)}"
        # Invariant 2: box string without closing └────┘ must emit E008_BOX_UNCLOSED or E008_BOX_BORDER
        if o_name == "box_valid" and c_name != "box_close":
            assert codes & {"E008_BOX_UNCLOSED", "E008_BOX_BORDER"}, (
                f"Missing box error on {(o_name, m_name, c_name)}: {diags}"
            )
        # Invariant 3: any tab outside box/docbox body must emit E001_TAB (or box border error)
        if m_name == "tab" and o_name == "normal_key":
            assert "E001_TAB" in codes, f"Missing E001_TAB on {(o_name, m_name, c_name)}"

    assert total_transitions == 4 * 6 * 4


def test_exhaustive_branch_and_pipe_matrix_invariants() -> None:
    """Exhaustively explore (branch_glyph x is_last x child_pipe) across all object branch types."""
    branches = [("├", False), ("└", True), ("┣", False), ("┗", True), ("╭", False), ("╰", True)]
    pipes = ["│", "┃", " "]
    positions = ["non_last", "last"]

    total_cases = 0
    for (branch, is_final), pipe, pos in product(branches, pipes, positions):
        total_cases += 1
        if pos == "last":
            src = f"┄ kkf: 0.3\nroot\n  {branch} a\n  {pipe}    └ 1\n"
        else:
            src = f"┄ kkf: 0.3\nroot\n  {branch} a\n  {pipe}    └ 1\n  └ b\n       └ 2\n"

        diags = lint_kkf(src)
        codes = {d.code for d in diags}

        if pos == "last" and not is_final:
            assert "W001" in codes
            # W001 must suppress cascading W004_EXTRA_PIPE
            assert "W004_EXTRA_PIPE" not in codes
        if pos == "last" and is_final and pipe in ("│", "┃"):
            assert "W004_EXTRA_PIPE" in codes
        if pos == "non_last" and pipe == " ":
            assert "W004_MISSING_PIPE" in codes

    assert total_cases == 6 * 3 * 2
