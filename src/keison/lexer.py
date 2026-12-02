"""Encoding validation, Box/Doc-Box scanning, and line tokenization for KEISON (.kkf) v1.0.1."""

from __future__ import annotations

import re
import unicodedata
from typing import Dict, List, Optional, Tuple

from keison.cst import LineToken
from keison.diagnostics import Diagnostic

KEY_BRANCHES_NON_FINAL = frozenset({"├", "┣", "╭"})
KEY_BRANCHES_FINAL = frozenset({"└", "┗", "╰"})
KEY_BRANCHES_ALL = KEY_BRANCHES_NON_FINAL | KEY_BRANCHES_FINAL
REQUIRED_BRANCHES = frozenset({"┣", "┗"})
VERTICAL_CHARS = frozenset({"│", "┃", "║"})

IDENT_RE = re.compile(r"^[A-Za-z_-][A-Za-z0-9_-]*$")
META_HEADER_RE = re.compile(r"^┄\s*([A-Za-z_-][A-Za-z0-9_-]*)\s*:\s*(.*)$")


def display_width(text: str) -> int:
    """Compute East Asian display width for Box String and right-margin wire alignment."""
    w = 0
    for ch in text:
        w += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
    return w


def split_inline_comment(text: str) -> Tuple[str, Optional[str]]:
    """Split trailing '┄┄ comment' outside double-quoted or raw strings."""
    in_quote = False
    escaped = False
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        if in_quote:
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_quote = False
            i += 1
            continue
        if ch == '"':
            in_quote = True
            i += 1
            continue
        if ch == "#" and i + 1 < n:
            hashes = 0
            j = i
            while j < n and text[j] == "#":
                hashes += 1
                j += 1
            if j < n and text[j] == '"':
                end_delim = '"' + ("#" * hashes)
                end_idx = text.find(end_delim, j + 1)
                if end_idx != -1:
                    i = end_idx + len(end_delim)
                    continue
        if text[i : i + 2] == "┄┄":
            return text[:i].rstrip(), text[i + 2 :].strip()
        i += 1
    return text.rstrip(), None


def validate_and_split_lines(source: str, diags: List[Diagnostic]) -> List[str]:
    """Validate UTF-8 hygiene (BOM, surrogates, noncharacters) and normalize CRLF -> LF."""
    src = source
    if src.startswith("\ufeff"):
        diags.append(Diagnostic("ERROR", "E001_BOM", 1, 0, debug_info="leading U+FEFF"))
        src = src.lstrip("\ufeff")

    for idx, ch in enumerate(src):
        cp = ord(ch)
        if 0xD800 <= cp <= 0xDFFF or (0xFDD0 <= cp <= 0xFDEF) or (cp & 0xFFFF) in (0xFFFE, 0xFFFF):
            line_no = src.count("\n", 0, idx) + 1
            diags.append(
                Diagnostic(
                    "ERROR",
                    "E001_UNICODE",
                    line_no,
                    0,
                    params={"codepoint": f"U+{cp:04X}"},
                    debug_info=f"forbidden codepoint U+{cp:04X} at offset {idx}",
                )
            )

    src = src.replace("\r\n", "\n").replace("\r", "\n")
    return src.split("\n")


def tokenize(source: str, diags: List[Diagnostic]) -> Tuple[Dict[str, str], List[LineToken], List[str]]:
    """Tokenize KKF source into (meta_headers, line_tokens, normalized_lines)."""
    lines = validate_and_split_lines(source, diags)
    meta: Dict[str, str] = {}
    tokens: List[LineToken] = []
    i = 0
    n = len(lines)

    # 1. Meta headers before root
    found_root = False
    while i < n:
        line = lines[i]
        line_no = i + 1
        stripped = line.strip()
        if not stripped:
            i += 1
            continue
        m_meta = META_HEADER_RE.match(stripped)
        if m_meta:
            meta[m_meta.group(1)] = m_meta.group(2).strip()
            i += 1
            continue
        if stripped == "root":
            found_root = True
            i += 1
            break
        diags.append(
            Diagnostic(
                "ERROR",
                "E001_ROOT",
                line_no,
                0,
                params={"found": stripped},
                debug_info=f"expected 'root', saw {stripped!r}",
            )
        )
        return meta, [], lines

    if not found_root:
        diags.append(Diagnostic("ERROR", "E001_ROOT", 1, 0, params={"found": "<EOF>"}, debug_info="missing root"))
        return meta, [], lines

    if "kkf" not in meta and "keison" not in meta:
        diags.append(Diagnostic("WARN", "W005", 1, 0, debug_info="meta header 'kkf' absent"))

    # 2. Body lines (FSM: NORMAL <-> DOC_BOX | BOX_STRING)
    while i < n:
        line = lines[i]
        line_no = i + 1
        if not line.strip():
            i += 1
            continue

        j = 0
        while j < len(line) and line[j] in (" ", "│", "┃", "║", "\t"):
            if line[j] == "\t":
                diags.append(Diagnostic("ERROR", "E001_TAB", line_no, j, debug_info=f"tab at col {j}"))
            j += 1

        if j >= len(line):
            i += 1
            continue

        prefix = line[:j]
        ch = line[j]
        rest_from_ch = line[j:]

        # Doc Box (╭┄...╮ ... ╰┄...╯)
        if rest_from_ch.startswith("╭┄"):
            start_line = line_no
            doc_col = j
            doc_lines: List[str] = [rest_from_ch.rstrip()]
            if "╮" not in rest_from_ch:
                diags.append(
                    Diagnostic(
                        "ERROR",
                        "E008_DOCBOX",
                        start_line,
                        doc_col,
                        debug_info="missing closing '╮' on doc box header",
                    )
                )
            closed = False
            i += 1
            while i < n:
                s_line = lines[i]
                s_no = i + 1
                if len(s_line) > doc_col and s_line[doc_col:].startswith("╰┄") and "╯" in s_line[doc_col:]:
                    doc_lines.append(s_line[doc_col:].rstrip())
                    closed = True
                    i += 1
                    break
                if len(s_line) <= doc_col or s_line[doc_col] != "┆":
                    diags.append(
                        Diagnostic(
                            "ERROR",
                            "E008_DOCBOX",
                            s_no,
                            doc_col,
                            debug_info=f"missing left '┆' at col {doc_col}",
                        )
                    )
                    i += 1
                    break
                doc_lines.append(s_line[doc_col:].rstrip())
                i += 1
            if not closed:
                diags.append(Diagnostic("ERROR", "E008_DOCBOX", start_line, doc_col, debug_info="unclosed doc box"))
            tokens.append(
                LineToken(
                    line_no=start_line,
                    raw=line,
                    col=doc_col,
                    kind="DOC_BOX",
                    prefix=prefix,
                    doc_box_lines=tuple(doc_lines),
                )
            )
            continue

        # Box String (┌───┐ ... └───┘)
        if ch == "┌" and rest_from_ch.startswith("┌─"):
            start_line = line_no
            box_col = j
            body_lines: List[str] = []
            closed = False
            i += 1
            while i < n:
                b_line = lines[i]
                b_no = i + 1
                if len(b_line) > box_col and b_line[box_col] == "└" and b_line[box_col:].startswith("└─"):
                    closed = True
                    i += 1
                    break
                if len(b_line) <= box_col or b_line[box_col] != "│":
                    diags.append(
                        Diagnostic(
                            "ERROR",
                            "E008_BOX_BORDER",
                            b_no,
                            box_col,
                            debug_info=f"missing left '│' at col {box_col}",
                        )
                    )
                    i += 1
                    break
                right_idx = b_line.rfind("│")
                if right_idx <= box_col:
                    diags.append(
                        Diagnostic(
                            "ERROR",
                            "E008_BOX_BORDER",
                            b_no,
                            box_col,
                            debug_info="missing right '│'",
                        )
                    )
                    i += 1
                    continue
                inner = b_line[box_col + 1 : right_idx]
                if inner.startswith(" "):
                    inner = inner[1:]
                inner = inner.rstrip(" ")
                body_lines.append(inner)
                i += 1
            if not closed:
                diags.append(Diagnostic("ERROR", "E008_BOX_UNCLOSED", start_line, box_col, debug_info="unclosed box"))
            tokens.append(
                LineToken(
                    line_no=start_line,
                    raw=line,
                    col=box_col,
                    kind="BOX_STRING",
                    prefix=prefix,
                    box_value="\n".join(body_lines),
                )
            )
            continue

        # Sibling dotted comment (├┄ / └┄)
        if rest_from_ch.startswith(("├┄", "└┄")):
            tokens.append(
                LineToken(
                    line_no=line_no,
                    raw=line,
                    col=j,
                    kind="COMMENT",
                    branch=rest_from_ch[:2],
                    rest=rest_from_ch[2:].strip(),
                    prefix=prefix,
                )
            )
            i += 1
            continue

        # Array item (╠══ / ╚══ / ╠× / ╚×)
        if ch in ("╠", "╚"):
            is_final = ch == "╚"
            is_breaker = False
            if rest_from_ch.startswith(f"{ch}×"):
                is_breaker = True
                after = rest_from_ch[2:].lstrip("═").strip()
                diags.append(Diagnostic("WARN", "W006", line_no, j, debug_info=f"array breaker {ch}×"))
            elif rest_from_ch.startswith(f"{ch}══"):
                after = rest_from_ch[3:]
            else:
                diags.append(
                    Diagnostic(
                        "ERROR",
                        "E001_ARRAY_BRANCH",
                        line_no,
                        j,
                        params={"branch": ch},
                        debug_info=f"malformed array branch at col {j}",
                    )
                )
                after = rest_from_ch[1:]
            clean_after, comment = split_inline_comment(after)
            tokens.append(
                LineToken(
                    line_no=line_no,
                    raw=line,
                    col=j,
                    kind="ARRAY_ITEM",
                    branch=ch,
                    rest=clean_after.strip(),
                    is_final=is_final,
                    is_breaker=is_breaker,
                    prefix=prefix,
                    inline_comment=comment,
                )
            )
            i += 1
            continue

        # Object key or value branch
        if ch in KEY_BRANCHES_ALL:
            is_final = ch in KEY_BRANCHES_FINAL
            is_required = ch in REQUIRED_BRANCHES
            is_optional = ch in ("╭", "╰")
            is_breaker = False
            if len(rest_from_ch) >= 2 and rest_from_ch[1] == "×":
                is_breaker = True
                after = rest_from_ch[2:]
                diags.append(Diagnostic("WARN", "W006", line_no, j, debug_info=f"object breaker {ch}×"))
            else:
                after = rest_from_ch[1:]
            clean_after, comment = split_inline_comment(after)
            tokens.append(
                LineToken(
                    line_no=line_no,
                    raw=line,
                    col=j,
                    kind="BRANCH",
                    branch=ch,
                    rest=clean_after.strip(),
                    is_final=is_final,
                    is_required=is_required,
                    is_optional=is_optional,
                    is_breaker=is_breaker,
                    prefix=prefix,
                    inline_comment=comment,
                )
            )
            i += 1
            continue

        diags.append(
            Diagnostic(
                "ERROR",
                "E001_CHAR",
                line_no,
                j,
                params={"char": ch},
                debug_info=f"unexpected structural char {ch!r} (U+{ord(ch):04X}) at col {j}",
            )
        )
        i += 1

    return meta, tokens, lines
