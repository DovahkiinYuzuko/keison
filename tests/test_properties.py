"""Hypothesis property-based tests: round-trip, CST idempotence, lint-cleanliness, and crash-freedom."""

import pytest

pytest.importorskip("hypothesis")
from hypothesis import example, given, settings, strategies as st

from keison import diff_values, format_kkf, format_kkf_cst, lint_kkf, parse_kkf

SAFE_KEYS = st.from_regex(r"[A-Za-z_][A-Za-z0-9_-]{0,12}", fullmatch=True)

SAFE_SCALARS = st.one_of(
    st.none(),
    st.booleans(),
    st.integers(min_value=-(2**62), max_value=2**62),
    st.floats(allow_nan=False, allow_infinity=False, width=64),
    st.text(
        alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\r\ufeff"),
        max_size=30,
    ),
)

KKF_VALUES = st.recursive(
    SAFE_SCALARS,
    lambda children: st.one_of(
        st.lists(children, max_size=4),
        st.dictionaries(SAFE_KEYS, children, max_size=4),
    ),
    max_leaves=12,
)

KKF_DOCS = st.dictionaries(SAFE_KEYS, KKF_VALUES, max_size=5)


@settings(max_examples=100, deadline=None)
@given(doc=KKF_DOCS)
@example(doc={"nonchar": "a\ufdd0b\uffff\U0001fffe"})
@example(doc={"box": "line1\n\ufdd0line2"})
def test_roundtrip_parse_format_equivalence(doc: dict) -> None:
    rendered = format_kkf(doc)
    assert parse_kkf(rendered) == doc
    assert parse_kkf(format_kkf_cst(rendered)) == doc


@settings(max_examples=100, deadline=None)
@given(doc=KKF_DOCS)
def test_formatter_and_cst_formatter_idempotence(doc: dict) -> None:
    once = format_kkf(doc)
    assert format_kkf(parse_kkf(once)) == once
    cst_once = format_kkf_cst(once)
    assert format_kkf_cst(cst_once) == cst_once


@settings(max_examples=100, deadline=None)
@given(doc=KKF_DOCS)
@example(doc={"nullable_first": None, "other": 1, "nullable_last": None})
def test_formatted_output_has_zero_lint_diagnostics(doc: dict) -> None:
    rendered = format_kkf(doc)
    assert lint_kkf(rendered) == []


@settings(max_examples=150, deadline=None)
@given(garbage=st.text(max_size=120))
def test_crash_freedom_on_arbitrary_unicode(garbage: str) -> None:
    assert isinstance(lint_kkf(garbage), list)


NONCHARACTERS = st.sampled_from(
    [chr(cp) for cp in range(0xFDD0, 0xFDF0)]
    + [chr((plane << 16) | low) for plane in range(17) for low in (0xFFFE, 0xFFFF)]
)


@settings(max_examples=100, deadline=None)
@given(prefix=st.text(max_size=5), nonchar=NONCHARACTERS, suffix=st.text(max_size=5), multiline=st.booleans())
def test_roundtrip_with_unicode_noncharacters(prefix: str, nonchar: str, suffix: str, multiline: bool) -> None:
    text = prefix + nonchar + ("\n" if multiline else "") + suffix
    text = text.replace("\r", "").replace("\ufeff", "")
    text = "".join(ch for ch in text if not 0xD800 <= ord(ch) <= 0xDFFF)
    doc = {"s": text, "list": [text]}
    assert parse_kkf(format_kkf(doc)) == doc


MUTATION_CHARS = ["├", "└", "│", "╠", "╚", "║", "┣", "┗", "╭", "╰", "┄", "┆", "×", "┌", "┐", "┘", "\t", " ", ""]


@settings(max_examples=60, deadline=None)
@given(
    doc=KKF_DOCS,
    comment_text=st.text(alphabet=st.characters(blacklist_categories=("Cs",), blacklist_characters="\r\n\ufeff"), max_size=20),
)
def test_metamorphic_comment_and_breaker_injection_invariance(doc: dict, comment_text: str) -> None:
    base_kkf = format_kkf(doc)
    lines = base_kkf.rstrip("\n").split("\n")
    root_idx = lines.index("root")
    injected = (
        lines[: root_idx + 1]
        + [
            f"  ├┄ {comment_text}",
            "  ├× _dead_branch",
            "  │    └ 999",
        ]
        + lines[root_idx + 1 :]
    )
    assert parse_kkf("\n".join(injected) + "\n") == doc


@settings(max_examples=60, deadline=None)
@given(a=KKF_DOCS, b=KKF_DOCS)
def test_metamorphic_diff_identity_and_symmetry(a: dict, b: dict) -> None:
    assert diff_values(a, a) == []
    ab = diff_values(a, b)
    ba = diff_values(b, a)
    assert sum(e.kind == "added" for e in ab) == sum(e.kind == "removed" for e in ba)
    assert sum(e.kind == "removed" for e in ab) == sum(e.kind == "added" for e in ba)


@settings(max_examples=100, deadline=None)
@given(
    doc=KKF_DOCS,
    pos_ratio=st.floats(min_value=0.0, max_value=1.0),
    replacement=st.sampled_from(MUTATION_CHARS),
)
def test_kkf_box_drawing_mutation_fuzzing_crash_freedom(doc: dict, pos_ratio: float, replacement: str) -> None:
    rendered = format_kkf(doc)
    idx = min(int(pos_ratio * len(rendered)), max(0, len(rendered) - 1))
    mutated = rendered[:idx] + replacement + rendered[idx + 1 :]
    assert isinstance(lint_kkf(mutated), list)


@pytest.mark.parametrize("sep,escaped", [("\x85", r"\u0085"), ("\u2028", r"\u2028"), ("\u2029", r"\u2029")])
def test_formatter_escapes_unicode_line_separators(sep: str, escaped: str) -> None:
    doc = {"single": f"a{sep}b", "multi": f"line1\nline2{sep}end"}
    rendered = format_kkf(doc)
    assert sep not in rendered
    assert escaped in rendered
    assert parse_kkf(rendered) == doc
