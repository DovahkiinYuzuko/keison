"""Formal grammar ambiguity verification using Lark Earley (ambiguity='explicit')."""

from pathlib import Path
from typing import List

import pytest

pytest.importorskip("lark")
from lark import Lark, Tree
from lark.indenter import Indenter

GRAMMAR_PATH = Path(__file__).parent.parent / "grammar" / "kkf.lark"


class _KkfTestIndenter(Indenter):
    NL_type = "NEWLINE"
    OPEN_PAREN_types: List[str] = []
    CLOSE_PAREN_types: List[str] = []
    INDENT_type = "INDENT"
    DEDENT_type = "DEDENT"
    tab_len = 2


def _strip_vertical_guides(src: str) -> str:
    out_lines: List[str] = []
    for line in src.splitlines():
        chars = list(line)
        i = 0
        while i < len(chars) and chars[i] in (" ", "│", "┃", "║"):
            chars[i] = " "
            i += 1
        out_lines.append("".join(chars))
    return "\n".join(out_lines) + "\n"


def _has_ambig_node(tree: Tree) -> bool:
    if tree.data == "_ambig":
        return True
    return any(_has_ambig_node(ch) for ch in tree.children if isinstance(ch, Tree))


def test_lark_earley_zero_ambiguities_including_v03_literals() -> None:
    grammar = GRAMMAR_PATH.read_text(encoding="utf-8")
    grammar_with_nl = grammar.replace("%declare INDENT DEDENT NEWLINE", "%declare INDENT DEDENT\nNEWLINE: /(\\r?\\n[ ]*)+/")
    parser = Lark(grammar_with_nl, parser="earley", ambiguity="explicit", postlex=_KkfTestIndenter())

    sample = """\
┄ kkf: 0.3
root
  ┣ app_info
  ┃    ┣ name
  ┃    │    └ "MyWebApp"
  ┃    ├ exp_num
  ┃    │    └ 1e5
  ┃    ├ multi_raw
  ┃    │    └ ##"contains "# safely"##
  ┃    ╰ nickname
  ┃         └ ∅ ┄┄ empty
  ├ server
  │    ├ timeout_ms ──(TM)
  │    │    └ 30_000
  │    └ ports
  │         ╠══ 80
  │         ╚══ 443
  └ worker
       ├ timeout_ms ◀──(TM)
       └ labels
            └ []
"""
    normalized = _strip_vertical_guides(sample)
    tree = parser.parse(normalized)
    assert not _has_ambig_node(tree), f"Grammar ambiguity detected:\n{tree.pretty()}"
