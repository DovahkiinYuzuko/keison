"""Canonical dict-to-KKF formatter AND lossless CST-preserving KKF formatter."""

from __future__ import annotations

import json
import math
from typing import Any, Dict, List, Optional

from keison.cst import DocumentCST, SyntaxBlock
from keison.diagnostics import KkfError
from keison.evaluator import parse_kkf_with_diagnostics
from keison.lexer import IDENT_RE, display_width
from keison.parser import TRIVIA_KINDS

UNICODE_LINE_SEPARATORS = frozenset({0x0085, 0x2028, 0x2029})  # NEL, LS, PS


def _must_escape_raw(cp: int) -> bool:
    """Code points that must be \\uXXXX-escaped in canonical KKF output:
    - Unicode noncharacters (forbidden raw by E001_UNICODE)
    - Unicode line separators U+0085 / U+2028 / U+2029 (prevent visual/tool line splits)
    """
    return (0xFDD0 <= cp <= 0xFDEF) or (cp & 0xFFFF) in (0xFFFE, 0xFFFF) or cp in UNICODE_LINE_SEPARATORS


def _has_raw_escapable(text: str) -> bool:
    return any(_must_escape_raw(ord(ch)) for ch in text)


def _json_escape_char(ch: str) -> str:
    """Escape one code point as \\uXXXX (astral planes become a UTF-16 surrogate pair)."""
    cp = ord(ch)
    if cp <= 0xFFFF:
        return f"\\u{cp:04x}"
    cp -= 0x10000
    return f"\\u{0xD800 + (cp >> 10):04x}\\u{0xDC00 + (cp & 0x3FF):04x}"


def _quote_string(text: str) -> str:
    """JSON-quote a string, escaping noncharacters so the output passes E001_UNICODE hygiene."""
    quoted = json.dumps(text, ensure_ascii=False)
    if not _has_raw_escapable(quoted):
        return quoted
    return "".join(_json_escape_char(ch) if _must_escape_raw(ord(ch)) else ch for ch in quoted)


def _format_key(key: str) -> str:
    return key if IDENT_RE.match(key) else _quote_string(key)


def _format_scalar(val: Any) -> str:
    if val is None:
        return "∅"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, int):
        return f"{val:_}" if abs(val) >= 10_000 else str(val)
    if isinstance(val, float):
        if math.isnan(val):
            return "#nan"
        if math.isinf(val):
            return "#inf" if val > 0 else "#-inf"
        return repr(val)
    if isinstance(val, str):
        return _quote_string(val)
    raise TypeError(f"Unsupported type for KKF formatting: {type(val).__name__}")


def _can_use_box_string(text: str) -> bool:
    """Use Box String for multiline strings whose lines don't end in trailing spaces."""
    if "\n" not in text or "\r" in text:
        return False
    if _has_raw_escapable(text):
        return False
    return all(not line.endswith(" ") for line in text.split("\n"))


def _format_box_string(text: str, prefix: str) -> List[str]:
    text_lines = text.split("\n")
    max_w = max((display_width(l) for l in text_lines), default=0)
    inner_w = max_w + 2
    out = [f"{prefix}┌{'─' * inner_w}┐"]
    for l in text_lines:
        pad = max_w - display_width(l)
        out.append(f"{prefix}│ {l}{' ' * pad} │")
    out.append(f"{prefix}└{'─' * inner_w}┘")
    return out


def format_kkf(data: Dict[str, Any], include_array_indices: bool = True, schema: Optional[str] = None) -> str:
    """Format a Python dict / JSON object into canonical KEISON (.kkf) v1.0.3."""
    lines: List[str] = ["┄ kkf: 1.0"]
    if schema:
        lines.append(f"┄ schema: {schema}")
    lines.append("root")

    def emit_value(val: Any, prefix: str) -> None:
        if isinstance(val, dict):
            if not val:
                lines.append(f"{prefix}└ {{}}")
                return
            emit_object(val, prefix)
        elif isinstance(val, list):
            if not val:
                lines.append(f"{prefix}└ []")
                return
            emit_array(val, prefix)
        elif isinstance(val, str) and _can_use_box_string(val):
            lines.extend(_format_box_string(val, prefix))
        else:
            lines.append(f"{prefix}└ {_format_scalar(val)}")

    def emit_object(obj: Dict[str, Any], prefix: str) -> None:
        items = list(obj.items())
        for idx, (k, v) in enumerate(items):
            is_last = idx == len(items) - 1
            if v is None:
                branch = "╰" if is_last else "╭"
            else:
                branch = "└" if is_last else "├"
            cont = " " if is_last else "│"
            lines.append(f"{prefix}{branch} {_format_key(k)}")
            emit_value(v, f"{prefix}{cont}    ")

    def emit_array(arr: List[Any], prefix: str) -> None:
        for idx, item in enumerate(arr):
            is_last = idx == len(arr) - 1
            branch = "╚══" if is_last else "╠══"
            cont = " " if is_last else "║"
            if isinstance(item, (dict, list)) and len(item) > 0:
                idx_comment = f" ┄┄ [{idx}]" if include_array_indices else ""
                lines.append(f"{prefix}{branch}{idx_comment}")
                emit_value(item, f"{prefix}{cont}    ")
            elif isinstance(item, str) and _can_use_box_string(item):
                idx_comment = f" ┄┄ [{idx}]" if include_array_indices else ""
                lines.append(f"{prefix}{branch}{idx_comment}")
                lines.extend(_format_box_string(item, f"{prefix}{cont}    "))
            else:
                scalar_str = "{}" if item == {} else ("[]" if item == [] else _format_scalar(item))
                lines.append(f"{prefix}{branch} {scalar_str}")

    if data:
        emit_object(data, "  ")
    return "\n".join(lines) + "\n"


def _canonical_branch(kind: str, is_required: bool, is_optional: bool, is_breaker: bool, is_last: bool) -> Tuple[str, str]:
    """Return (branch_glyph, continuation_pipe) for a CST block."""
    if kind == "ARRAY_ITEM":
        head = "╚" if is_last else "╠"
        glyph = f"{head}×" if is_breaker else f"{head}══"
        cont = " " if is_last else "║"
        return glyph, cont
    if is_required:
        head = "┗" if is_last else "┣"
        cont = " " if is_last else "┃"
    elif is_optional:
        head = "╰" if is_last else "╭"
        cont = " " if is_last else "│"
    else:
        head = "└" if is_last else "├"
        cont = " " if is_last else "│"
    glyph = f"{head}×" if is_breaker else head
    return glyph, cont


def format_cst(doc: DocumentCST) -> str:
    """Format an existing DocumentCST canonically while preserving comments, Doc Boxes,
    Protected (┣/┗), Nullable (╭/╰), Breakers (×), References (──/◀──), and Box Strings."""
    lines: List[str] = []
    if "kkf" in doc.meta:
        lines.append(f"┄ kkf: {doc.meta['kkf']}")
    elif "keison" in doc.meta:
        lines.append(f"┄ keison: {doc.meta['keison']}")
    else:
        lines.append("┄ kkf: 1.0")
    for mk, mv in doc.meta.items():
        if mk in ("kkf", "keison"):
            continue
        lines.append(f"┄ {mk}: {mv}")
    lines.append("root")

    def emit_blocks(blocks: List[SyntaxBlock], prefix: str) -> None:
        non_trivia = [idx for idx, b in enumerate(blocks) if b.token.kind not in TRIVIA_KINDS]
        last_non_trivia = non_trivia[-1] if non_trivia else -1
        last_overall = len(blocks) - 1

        for idx, blk in enumerate(blocks):
            tok = blk.token
            if tok.kind == "DOC_BOX":
                for dl in tok.doc_box_lines:
                    lines.append(f"{prefix}{dl}")
                continue
            if tok.kind == "COMMENT":
                # Keep └┄ only if it is the very last item in the block; otherwise ├┄
                c_branch = "└┄" if idx == last_overall else "├┄"
                lines.append(f"{prefix}{c_branch} {tok.rest}" if tok.rest else f"{prefix}{c_branch}")
                continue
            if tok.kind == "BOX_STRING":
                lines.extend(_format_box_string(tok.box_value or "", prefix))
                continue

            is_last = idx == last_non_trivia
            glyph, cont = _canonical_branch(tok.kind, tok.is_required, tok.is_optional, tok.is_breaker, is_last)
            # If a single scalar child value has no children and isn't a ref call, keep thin └
            comment_suffix = f" ┄┄ {tok.inline_comment}" if tok.inline_comment else ""
            if tok.rest:
                lines.append(f"{prefix}{glyph} {tok.rest}{comment_suffix}")
            else:
                lines.append(f"{prefix}{glyph}{comment_suffix}")

            if blk.children:
                # Preserve continuation pipe if any non-trivia or trailing trivia follows
                has_following_non_trivia = idx < last_non_trivia
                child_cont = cont if has_following_non_trivia else " "
                emit_blocks(blk.children, f"{prefix}{child_cont}    ")

    if doc.blocks:
        emit_blocks(doc.blocks, "  ")
    return "\n".join(lines) + "\n"


def format_kkf_cst(source: str) -> str:
    """Parse KKF source and re-emit canonical KKF while preserving all CST metadata and comments."""
    _, diags, doc = parse_kkf_with_diagnostics(source)
    errors = [d for d in diags if d.severity == "ERROR"]
    if errors:
        raise KkfError(errors)
    return format_cst(doc)
