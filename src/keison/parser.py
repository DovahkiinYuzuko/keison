"""Build an immutable DocumentCST from tokens and check vertical-pipe / closure rules."""

from __future__ import annotations

from typing import List, Tuple

from keison.cst import DocumentCST, LineToken, SyntaxBlock
from keison.diagnostics import Diagnostic
from keison.lexer import VERTICAL_CHARS, tokenize

TRIVIA_KINDS = frozenset({"COMMENT", "DOC_BOX"})


def _build_blocks(tokens: List[LineToken], base_col: int, diags: List[Diagnostic]) -> List[SyntaxBlock]:
    blocks: List[SyntaxBlock] = []
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok.col < base_col:
            break
        if tok.col > base_col:
            diags.append(
                Diagnostic(
                    "ERROR",
                    "E001_INDENT",
                    tok.line_no,
                    tok.col,
                    params={"expected": base_col, "actual": tok.col},
                    debug_info=f"expected col {base_col}, got {tok.col}",
                )
            )
            i += 1
            continue
        raw_children: List[LineToken] = []
        i += 1
        while i < n and tokens[i].col > base_col:
            raw_children.append(tokens[i])
            i += 1
        child_blocks = _build_blocks(raw_children, raw_children[0].col, diags) if raw_children else []
        blocks.append(SyntaxBlock(token=tok, children=child_blocks))

    _check_sibling_closures_and_pipes(blocks, base_col, diags)
    return blocks


def _iter_descendant_tokens(block: SyntaxBlock) -> List[LineToken]:
    out: List[LineToken] = []
    for ch in block.children:
        out.append(ch.token)
        out.extend(_iter_descendant_tokens(ch))
    return out


def _expected_closing_branch(tok: LineToken) -> str:
    if tok.kind == "ARRAY_ITEM":
        return "╚══"
    if tok.is_required:
        return "┗"
    if tok.is_optional:
        return "╰"
    return "└"


def _check_sibling_closures_and_pipes(blocks: List[SyntaxBlock], base_col: int, diags: List[Diagnostic]) -> None:
    non_trivia = [idx for idx, blk in enumerate(blocks) if blk.token.kind not in TRIVIA_KINDS]
    if not non_trivia:
        return
    last_idx = non_trivia[-1]
    for idx, blk in enumerate(blocks):
        tok = blk.token
        if tok.kind in TRIVIA_KINDS:
            continue
        is_last = idx == last_idx
        w001_emitted = False
        if is_last and not tok.is_final and tok.kind in ("BRANCH", "ARRAY_ITEM"):
            w001_emitted = True
            expected = _expected_closing_branch(tok)
            diags.append(
                Diagnostic(
                    "WARN",
                    "W001",
                    tok.line_no,
                    tok.col,
                    params={"branch": tok.branch, "expected": expected},
                    debug_info=f"trailing non-final branch {tok.branch!r}",
                )
            )
        for desc in _iter_descendant_tokens(blk):
            if base_col < len(desc.prefix):
                pipe_ch = desc.prefix[base_col]
                if is_last and pipe_ch in VERTICAL_CHARS:
                    if not w001_emitted:
                        diags.append(
                            Diagnostic(
                                "WARN",
                                "W004_EXTRA_PIPE",
                                desc.line_no,
                                base_col,
                                params={"pipe": pipe_ch, "col": base_col},
                                debug_info=f"stray pipe {pipe_ch!r} at col {base_col}",
                            )
                        )
                elif not is_last and pipe_ch == " ":
                    diags.append(
                        Diagnostic(
                            "WARN",
                            "W004_MISSING_PIPE",
                            desc.line_no,
                            base_col,
                            params={"col": base_col},
                            debug_info=f"broken vertical pipe at col {base_col}",
                        )
                    )


def parse_cst(source: str) -> Tuple[DocumentCST, List[Diagnostic]]:
    """Parse KKF text into an immutable DocumentCST plus structural diagnostics."""
    diags: List[Diagnostic] = []
    meta, tokens, lines = tokenize(source, diags)
    if not tokens:
        return DocumentCST(meta=meta, blocks=[], lines=lines), diags
    blocks = _build_blocks(tokens, tokens[0].col, diags)
    return DocumentCST(meta=meta, blocks=blocks, lines=lines), diags
