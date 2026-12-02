"""Evaluate a DocumentCST into Python/JSON data with KEISON (.kkf) v1.0.2 semantic checks."""

from __future__ import annotations

import copy
import json
import re
from typing import Any, Dict, List, Optional, Tuple

from keison.cst import DocumentCST, SyntaxBlock
from keison.diagnostics import Diagnostic, KkfError
from keison.lexer import IDENT_RE
from keison.parser import TRIVIA_KINDS, parse_cst

MAX_NESTING_DEPTH = 64
_INVALID = object()
MAX_EXPANDED_NODES = 10_000
INT64_MIN = -(2**63)
INT64_MAX = 2**63 - 1

FORBIDDEN_IMPLICIT = frozenset(
    {"yes", "no", "on", "off", "Yes", "No", "On", "Off", "YES", "NO", "True", "False", "null", "NULL"}
)

# Strict numeric patterns matching grammar/kkf.lark:
# - No leading zero on multi-digit integer part (00.5, 01e5 rejected)
# - Underscores allowed only between digits (1_.5, 1._5, 1e_5, 1__0 rejected)
_VALID_DEC_INT_RE = re.compile(r"^[+-]?(0|[1-9](?:_?[0-9])*)$")
_VALID_FLOAT_RE = re.compile(
    r"^[+-]?(0|[1-9](?:_?[0-9])*)"
    r"(?:\.[0-9](?:_?[0-9])*(?:[eE][+-]?[0-9](?:_?[0-9])*)?|[eE][+-]?[0-9](?:_?[0-9])*)$"
)
_LEADING_ZERO_INT_RE = re.compile(r"^[+-]?0[0-9_]+$")
_LEADING_ZERO_FLOAT_RE = re.compile(r"^[+-]?0[0-9_]+(?:\.[0-9_]*|[eE][+-]?[0-9_]*)$")


def _count_nodes(obj: Any) -> int:
    if isinstance(obj, dict):
        return 1 + sum(_count_nodes(v) for v in obj.values())
    if isinstance(obj, list):
        return 1 + sum(_count_nodes(v) for v in obj)
    return 1


def _parse_raw_string(s: str) -> Tuple[bool, Optional[str], Optional[str]]:
    """Parse strict raw string #"..."# / ##"..."## without greedy over-matching."""
    hashes = 0
    while hashes < len(s) and s[hashes] == "#":
        hashes += 1
    if hashes == 0 or hashes >= len(s) or s[hashes] != '"':
        return False, None, None  # not a raw string
    end_delim = '"' + ("#" * hashes)
    end_idx = s.find(end_delim, hashes + 1)
    if end_idx == -1:
        return True, None, "unclosed raw string"
    if end_idx + len(end_delim) != len(s):
        return True, None, "trailing characters after raw string closing delimiter"
    return True, s[hashes + 1 : end_idx], None


def parse_scalar_literal(raw: str, line_no: int, col: int, diags: List[Diagnostic]) -> Tuple[bool, Any]:
    s = raw.strip()
    if not s:
        diags.append(Diagnostic("ERROR", "E004", line_no, col, params={"key": "<value>"}, debug_info="empty scalar"))
        return False, None

    if s in ("∅", "#null"):
        return True, None
    if s == "[]":
        return True, []
    if s == "{}":
        return True, {}
    if s == "true":
        return True, True
    if s == "false":
        return True, False

    if s in FORBIDDEN_IMPLICIT:
        diags.append(Diagnostic("ERROR", "E005_IMPLICIT", line_no, col, params={"value": s}, debug_info=f"implicit {s!r}"))
        return False, None

    if s == "#inf":
        return True, float("inf")
    if s == "#-inf":
        return True, float("-inf")
    if s == "#nan":
        return True, float("nan")

    if s.startswith("#"):
        is_raw, raw_val, raw_err = _parse_raw_string(s)
        if is_raw:
            if raw_err is not None:
                diags.append(Diagnostic("ERROR", "E005_STRING", line_no, col, params={"value": s}, debug_info=raw_err))
                return False, None
            return True, raw_val

    if s.startswith('"'):
        if not s.endswith('"') or len(s) < 2:
            diags.append(Diagnostic("ERROR", "E005_STRING", line_no, col, params={"value": s}, debug_info="unclosed string"))
            return False, None
        try:
            return True, json.loads(s)
        except json.JSONDecodeError as e:
            diags.append(Diagnostic("ERROR", "E005_STRING", line_no, col, params={"value": s}, debug_info=str(e)))
            return False, None

    if _LEADING_ZERO_INT_RE.match(s):
        diags.append(Diagnostic("ERROR", "E005_OCTAL", line_no, col, params={"value": s}, debug_info="leading-zero octal"))
        return False, None

    if _LEADING_ZERO_FLOAT_RE.match(s):
        diags.append(Diagnostic("ERROR", "E005_NUMBER", line_no, col, params={"value": s}, debug_info="leading-zero float"))
        return False, None

    m_rad = re.match(r"^([+-]?)(0[xXbBoO])([0-9A-Fa-f_]+)$", s)
    if m_rad:
        sign, prefix, digits = m_rad.groups()
        if "__" in digits or digits.startswith("_") or digits.endswith("_"):
            diags.append(Diagnostic("ERROR", "E005_NUMBER", line_no, col, params={"value": s}, debug_info="bad underscore"))
            return False, None
        base = {"0x": 16, "0b": 2, "0o": 8}[prefix.lower()]
        try:
            num = int(sign + digits.replace("_", ""), base)
        except ValueError:
            diags.append(Diagnostic("ERROR", "E005_NUMBER", line_no, col, params={"value": s}, debug_info="invalid radix int"))
            return False, None
        if num < INT64_MIN or num > INT64_MAX:
            diags.append(Diagnostic("ERROR", "E005_RANGE", line_no, col, params={"value": s}, debug_info="int64 overflow"))
            return False, None
        return True, num

    if _VALID_DEC_INT_RE.match(s):
        num = int(s.replace("_", ""), 10)
        if num < INT64_MIN or num > INT64_MAX:
            diags.append(Diagnostic("ERROR", "E005_RANGE", line_no, col, params={"value": s}, debug_info="int64 overflow"))
            return False, None
        return True, num

    if _VALID_FLOAT_RE.match(s):
        try:
            return True, float(s.replace("_", ""))
        except ValueError:
            pass

    if re.match(r"^[+-]?[0-9][0-9_.eE+-]*$", s):
        diags.append(Diagnostic("ERROR", "E005_NUMBER", line_no, col, params={"value": s}, debug_info="malformed numeric literal"))
        return False, None

    diags.append(Diagnostic("ERROR", "E005_LITERAL", line_no, col, params={"value": s}, debug_info=f"unparsed scalar {s!r}"))
    return False, None


class _Evaluator:
    def __init__(self, diags: List[Diagnostic]):
        self.diags = diags
        self.refs: Dict[str, Any] = {}
        self.ref_sizes: Dict[str, int] = {}
        self.expanded_nodes = 0

    def _parse_key_header(self, rest: str, line_no: int, col: int) -> Tuple[Optional[str], Optional[str], Optional[str]]:
        s = rest.strip()
        if not s:
            self.diags.append(Diagnostic("ERROR", "E004", line_no, col, params={"key": "<empty>"}, debug_info="empty key"))
            return None, None, None

        if s.startswith('"'):
            end = 1
            escaped = False
            while end < len(s):
                if escaped:
                    escaped = False
                elif s[end] == "\\":
                    escaped = True
                elif s[end] == '"':
                    break
                end += 1
            if end >= len(s):
                self.diags.append(Diagnostic("ERROR", "E005_STRING", line_no, col, params={"value": s}, debug_info="unclosed key"))
                return None, None, None
            try:
                key_name = json.loads(s[: end + 1])
            except json.JSONDecodeError as e:
                self.diags.append(Diagnostic("ERROR", "E005_STRING", line_no, col, params={"value": s}, debug_info=str(e)))
                return None, None, None
            tail = s[end + 1 :].strip()
        else:
            parts = s.split(None, 1)
            key_name = parts[0]
            tail = parts[1].strip() if len(parts) > 1 else ""
            if not IDENT_RE.match(key_name):
                self.diags.append(
                    Diagnostic("ERROR", "E005_KEY", line_no, col, params={"key": key_name}, debug_info="invalid bare key")
                )
                return None, None, None

        if not tail:
            return key_name, None, None

        if tail in ("[Array]", "[Object]"):
            self.diags.append(
                Diagnostic("WARN", "W003", line_no, col, params={"key": key_name, "label": tail}, debug_info="deprecated type label")
            )
            return key_name, None, None

        m_def = re.match(r"^──\(([^)]+)\)$", tail)
        if m_def:
            label = m_def.group(1)
            if not IDENT_RE.match(label):
                self.diags.append(Diagnostic("ERROR", "E006_LABEL", line_no, col, params={"label": label}, debug_info="bad ref label"))
                return key_name, None, None
            return key_name, label, None

        m_call = re.match(r"^◀──\(([^)]+)\)$", tail)
        if m_call:
            label = m_call.group(1)
            if not IDENT_RE.match(label):
                self.diags.append(Diagnostic("ERROR", "E006_LABEL", line_no, col, params={"label": label}, debug_info="bad ref label"))
                return key_name, None, None
            return key_name, None, label

        self.diags.append(
            Diagnostic(
                "ERROR",
                "E003",
                line_no,
                col,
                params={"key": key_name, "tail": tail},
                debug_info=f"inline value on key line: {tail!r}",
            )
        )
        return None, None, None

    def eval_object(self, blocks: List[SyntaxBlock], depth: int) -> Dict[str, Any]:
        if depth > MAX_NESTING_DEPTH:
            self.diags.append(
                Diagnostic("ERROR", "E007", blocks[0].token.line_no, blocks[0].token.col, params={"limit": MAX_NESTING_DEPTH})
            )
            return {}

        result: Dict[str, Any] = {}
        for blk in blocks:
            tok = blk.token
            if tok.kind in TRIVIA_KINDS or tok.is_breaker:
                continue
            if tok.kind != "BRANCH":
                self.diags.append(
                    Diagnostic("ERROR", "E001_NODE", tok.line_no, tok.col, debug_info=f"expected BRANCH, got {tok.kind}")
                )
                continue

            key_name, ref_def, ref_call = self._parse_key_header(tok.rest, tok.line_no, tok.col)
            if key_name is None:
                continue
            if key_name in result:
                self.diags.append(Diagnostic("ERROR", "E002", tok.line_no, tok.col, params={"key": key_name}))
                continue

            if ref_call is not None:
                if blk.children:
                    self.diags.append(Diagnostic("ERROR", "E006_CHILDREN", tok.line_no, tok.col, params={"label": ref_call}))
                if ref_call not in self.refs:
                    self.diags.append(Diagnostic("ERROR", "E006_UNDEF", tok.line_no, tok.col, params={"label": ref_call}))
                    continue
                projected = self.expanded_nodes + self.ref_sizes[ref_call]
                if projected > MAX_EXPANDED_NODES:
                    self.diags.append(
                        Diagnostic("ERROR", "E006_LIMIT", tok.line_no, tok.col, params={"limit": MAX_EXPANDED_NODES})
                    )
                    return result
                self.expanded_nodes = projected
                val = copy.deepcopy(self.refs[ref_call])
                result[key_name] = val
                continue

            active_children = [c for c in blk.children if c.token.kind not in TRIVIA_KINDS]
            if not active_children:
                self.diags.append(Diagnostic("ERROR", "E004", tok.line_no, tok.col, params={"key": key_name}))
                continue

            val = self.eval_children(blk.children, depth + 1)
            if val is _INVALID:
                continue
            if val is None and not tok.is_optional:
                self.diags.append(
                    Diagnostic(
                        "WARN",
                        "W007",
                        tok.line_no,
                        tok.col,
                        params={"key": key_name},
                        debug_info=f"null value on non-nullable branch {tok.branch!r}",
                    )
                )
            if ref_def is not None:
                if ref_def in self.refs:
                    self.diags.append(Diagnostic("ERROR", "E006_DUP", tok.line_no, tok.col, params={"label": ref_def}))
                else:
                    self.refs[ref_def] = copy.deepcopy(val)
                    self.ref_sizes[ref_def] = _count_nodes(val)
            result[key_name] = val

        return result

    def eval_array(self, blocks: List[SyntaxBlock], depth: int) -> List[Any]:
        if depth > MAX_NESTING_DEPTH:
            self.diags.append(
                Diagnostic("ERROR", "E007", blocks[0].token.line_no, blocks[0].token.col, params={"limit": MAX_NESTING_DEPTH})
            )
            return []

        items: List[Any] = []
        for blk in blocks:
            tok = blk.token
            if tok.kind in TRIVIA_KINDS or tok.is_breaker:
                continue
            if tok.kind != "ARRAY_ITEM":
                self.diags.append(
                    Diagnostic("ERROR", "E001_NODE", tok.line_no, tok.col, debug_info=f"expected ARRAY_ITEM, got {tok.kind}")
                )
                continue

            if tok.rest:
                if blk.children:
                    self.diags.append(
                        Diagnostic("ERROR", "E003", tok.line_no, tok.col, params={"key": "[]", "tail": tok.rest})
                    )
                ok, val = parse_scalar_literal(tok.rest, tok.line_no, tok.col, self.diags)
                if ok:
                    items.append(val)
            else:
                active = [c for c in blk.children if c.token.kind not in TRIVIA_KINDS]
                if not active:
                    self.diags.append(Diagnostic("ERROR", "E004", tok.line_no, tok.col, params={"key": "[]"}))
                    continue
                items.append(self.eval_children(blk.children, depth + 1))

        return items

    def eval_children(self, blocks: List[SyntaxBlock], depth: int) -> Any:
        active = [b for b in blocks if b.token.kind not in TRIVIA_KINDS]
        if not active:
            return None

        first = active[0].token
        if first.kind == "BOX_STRING":
            if len(active) > 1:
                self.diags.append(
                    Diagnostic("ERROR", "E001_NODE", active[1].token.line_no, active[1].token.col, debug_info="sibling after box")
                )
            return first.box_value

        if first.kind == "ARRAY_ITEM":
            return self.eval_array(blocks, depth)

        if len(active) == 1:
            only = active[0]
            if not only.children and not only.token.is_breaker and not re.search(r"\s◀──\([^)]+\)$", only.token.rest):
                if only.token.is_required:
                    self.diags.append(Diagnostic("WARN", "W002", only.token.line_no, only.token.col))
                ok, val = parse_scalar_literal(only.token.rest, only.token.line_no, only.token.col, self.diags)
                return val if ok else _INVALID

        return self.eval_object(blocks, depth)


def evaluate_cst(doc: DocumentCST, diags: List[Diagnostic]) -> Optional[Dict[str, Any]]:
    if not doc.blocks:
        return None if any(d.severity == "ERROR" for d in diags) else {}
    ev = _Evaluator(diags)
    data = ev.eval_object(doc.blocks, depth=1)
    if any(d.severity == "ERROR" for d in diags):
        return None
    return data


def parse_kkf_with_diagnostics(source: str) -> Tuple[Optional[Dict[str, Any]], List[Diagnostic], DocumentCST]:
    doc, diags = parse_cst(source)
    data = evaluate_cst(doc, diags)
    diags.sort(key=lambda d: (d.line, d.col))
    return data, diags, doc


def parse_kkf(source: str) -> Dict[str, Any]:
    data, diags, _ = parse_kkf_with_diagnostics(source)
    errors = [d for d in diags if d.severity == "ERROR"]
    if errors:
        raise KkfError(errors)
    return data if data is not None else {}
