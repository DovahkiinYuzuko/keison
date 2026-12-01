"""Generate a Markdown configuration reference table directly from a KEISON (.kkf) document (`kkf doc`)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, List, Tuple

from keison.cst import SyntaxBlock
from keison.diagnostics import KkfError
from keison.diff import _extract_key_name, json_safe_value
from keison.evaluator import parse_kkf_with_diagnostics
from keison.parser import TRIVIA_KINDS


@dataclass(frozen=True)
class DocRow:
    path: str
    type_name: str
    protected: bool
    nullable: bool
    value_preview: str
    notes: str


def _type_name(val: Any) -> str:
    if val is None:
        return "null"
    if isinstance(val, bool):
        return "bool"
    if isinstance(val, int):
        return "int"
    if isinstance(val, float):
        return "float"
    if isinstance(val, str):
        return "string"
    if isinstance(val, list):
        return "array"
    if isinstance(val, dict):
        return "object"
    return type(val).__name__


def _escape_md_code(text: str) -> str:
    """Wrap text in Markdown inline code safely even when it contains backticks or pipes."""
    safe = text.replace("|", "\\|")
    if "`" in safe:
        return f"`` {safe} ``"
    return f"`{safe}`"


def _preview(val: Any) -> str:
    if val is None:
        return "`∅`"
    if isinstance(val, (dict, list)):
        if not val:
            return "`{}`" if isinstance(val, dict) else "`[]`"
        return f"({len(val)} items)"
    if isinstance(val, str) and "\n" in val:
        first = val.split("\n", 1)[0]
        return f"{_escape_md_code(first + '...')} (multiline)"
    return _escape_md_code(json.dumps(json_safe_value(val), ensure_ascii=False, allow_nan=False))


def _lookup_path(data: Any, path: Tuple[str, ...]) -> Any:
    cur = data
    for seg in path:
        if isinstance(cur, dict) and seg in cur:
            cur = cur[seg]
        elif isinstance(cur, list) and seg.startswith("[") and seg.endswith("]"):
            idx = int(seg[1:-1])
            cur = cur[idx] if 0 <= idx < len(cur) else None
        else:
            return None
    return cur


def extract_doc_rows(source: str) -> List[DocRow]:
    """Extract documentation rows from active KKF nodes (including objects inside arrays,
    ignoring broken × subtrees)."""
    data, diags, doc = parse_kkf_with_diagnostics(source)
    errors = [d for d in diags if d.severity == "ERROR"]
    if errors:
        raise KkfError(errors)

    rows: List[DocRow] = []

    def walk(blocks: List[SyntaxBlock], prefix: Tuple[str, ...]) -> None:
        pending_comments: List[str] = []
        arr_idx = 0
        for blk in blocks:
            tok = blk.token
            if tok.kind == "COMMENT":
                if tok.rest:
                    pending_comments.append(tok.rest)
                continue
            if tok.kind == "DOC_BOX" or tok.is_breaker:
                pending_comments.clear()
                continue
            if tok.kind == "ARRAY_ITEM":
                pending_comments.clear()
                if blk.children:
                    walk(blk.children, prefix + (f"[{arr_idx}]",))
                arr_idx += 1
                continue
            if tok.kind != "BRANCH":
                pending_comments.clear()
                continue
            if not blk.children and "◀──(" not in tok.rest:
                pending_comments.clear()
                continue

            key = _extract_key_name(tok.rest)
            cur_path = prefix + (key,)
            val = _lookup_path(data, cur_path)

            note_parts = list(pending_comments)
            pending_comments.clear()
            if tok.inline_comment:
                note_parts.append(tok.inline_comment)
            active_children = [c for c in blk.children if c.token.kind not in TRIVIA_KINDS]
            if len(active_children) == 1 and active_children[0].token.inline_comment:
                note_parts.append(active_children[0].token.inline_comment)

            rows.append(
                DocRow(
                    path=".".join(cur_path),
                    type_name=_type_name(val),
                    protected=tok.is_required,
                    nullable=tok.is_optional,
                    value_preview=_preview(val),
                    notes=" / ".join(note_parts).replace("|", "\\|"),
                )
            )

            if isinstance(val, (dict, list)) and blk.children:
                walk(blk.children, cur_path)

    walk(doc.blocks, ())
    return rows


def render_doc_markdown(source: str, title: str = "KEISON Configuration Reference") -> str:
    """Render a Markdown table summarizing all active keys, constraints, and comments."""
    rows = extract_doc_rows(source)
    lines = [
        f"# {title}",
        "",
        "| Key | Type | Protected (`┣`) | Nullable (`╭`) | Value | Notes |",
        "| :--- | :--- | :---: | :---: | :--- | :--- |",
    ]
    for r in rows:
        prot = "Yes" if r.protected else "-"
        null = "Yes" if r.nullable else "-"
        lines.append(f"| `{r.path}` | `{r.type_name}` | {prot} | {null} | {r.value_preview} | {r.notes} |")
    return "\n".join(lines) + "\n"
