"""Multi-mode viewer (`kkf view`: wired / ascii / linear) and reference blast-radius tracer (`kkf trace`)."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple

from keison.cst import DocumentCST, SyntaxBlock
from keison.diagnostics import KkfError
from keison.diff import _extract_key_name, json_safe_value
from keison.evaluator import parse_kkf_with_diagnostics
from keison.lexer import display_width
from keison.parser import TRIVIA_KINDS, parse_cst

_REF_DEF_RE = re.compile(r"──\(([A-Za-z_-][A-Za-z0-9_-]*)\)$")
_REF_CALL_RE = re.compile(r"◀──\(([A-Za-z_-][A-Za-z0-9_-]*)\)$")


@dataclass(frozen=True)
class Wire:
    label: str
    def_line: int  # 0-based line index
    call_lines: Tuple[int, ...]  # 0-based line indices
    lane: int


def _collect_active_refs_from_cst(doc: DocumentCST) -> Tuple[Dict[str, Tuple[int, str]], Dict[str, List[Tuple[int, str]]]]:
    """Extract active reference definitions and calls strictly from CST (never inside broken × subtrees,
    Box Strings, or Doc Boxes)."""
    defs: Dict[str, Tuple[int, str]] = {}
    calls: Dict[str, List[Tuple[int, str]]] = {}

    def walk(blocks: List[SyntaxBlock], prefix: Tuple[str, ...]) -> None:
        arr_idx = 0
        for blk in blocks:
            tok = blk.token
            if tok.kind in TRIVIA_KINDS or tok.kind == "BOX_STRING" or tok.is_breaker:
                continue
            if tok.kind == "ARRAY_ITEM":
                child_prefix = prefix + (f"[{arr_idx}]",)
                arr_idx += 1
                if blk.children:
                    walk(blk.children, child_prefix)
                continue
            if tok.kind == "BRANCH":
                key = _extract_key_name(tok.rest)
                cur_path = prefix + (key,)
                path_str = ".".join(cur_path)
                m_call = _REF_CALL_RE.search(tok.rest)
                if m_call:
                    calls.setdefault(m_call.group(1), []).append((tok.line_no - 1, path_str))
                    continue
                m_def = _REF_DEF_RE.search(tok.rest)
                if m_def and m_def.group(1) not in defs:
                    defs[m_def.group(1)] = (tok.line_no - 1, path_str)
                if blk.children:
                    walk(blk.children, cur_path)

    walk(doc.blocks, ())
    return defs, calls


def _assign_lanes(raw_wires: List[Tuple[str, int, Tuple[int, ...]]]) -> List[Wire]:
    """Interval graph coloring: reuse lanes for non-overlapping wire intervals to minimize width."""
    ordered = sorted(raw_wires, key=lambda item: (item[1], item[2][-1]))
    lane_end: List[int] = []
    assigned: List[Wire] = []
    for label, def_line, call_lines in ordered:
        end_line = call_lines[-1]
        chosen_lane: Optional[int] = None
        for idx, occupied_until in enumerate(lane_end):
            if occupied_until < def_line:
                chosen_lane = idx
                lane_end[idx] = end_line
                break
        if chosen_lane is None:
            chosen_lane = len(lane_end)
            lane_end.append(end_line)
        assigned.append(Wire(label=label, def_line=def_line, call_lines=call_lines, lane=chosen_lane))
    return assigned


def render_wired_view(source: str) -> str:
    """Render KKF with physical right-margin jump wires connecting active ──(ID) to ◀──(ID)."""
    doc, _ = parse_cst(source)
    raw_lines = doc.lines
    while raw_lines and raw_lines[-1] == "":
        raw_lines = raw_lines[:-1]
    if not raw_lines:
        return "\n"

    defs, calls = _collect_active_refs_from_cst(doc)
    raw_wires: List[Tuple[str, int, Tuple[int, ...]]] = []
    for label, (def_line, _) in defs.items():
        valid_calls = tuple(sorted(c_line for c_line, _ in calls.get(label, []) if c_line > def_line))
        if valid_calls:
            raw_wires.append((label, def_line, valid_calls))

    if not raw_wires:
        return "\n".join(raw_lines) + "\n"

    wires = _assign_lanes(raw_wires)
    max_w = max((display_width(l) for l in raw_lines), default=0)
    margin_base = max_w + 2
    lane_stride = 3

    out_lines: List[str] = []
    for idx, line in enumerate(raw_lines):
        active_on_line = [w for w in wires if w.def_line <= idx <= w.call_lines[-1]]
        if not active_on_line:
            out_lines.append(line)
            continue

        max_lane = max(w.lane for w in active_on_line)
        pad_to_base = margin_base - display_width(line)

        endpoint_wire: Optional[Wire] = None
        endpoint_kind = ""
        for w in active_on_line:
            if idx == w.def_line:
                endpoint_wire = w
                endpoint_kind = "def"
                break
            if idx in w.call_lines:
                endpoint_wire = w
                endpoint_kind = "call_last" if idx == w.call_lines[-1] else "call_mid"
                break

        if endpoint_wire is not None:
            if endpoint_kind == "def":
                lead = " " + "─" * max(1, pad_to_base - 1)
            else:
                lead = " ◀" + "─" * max(0, pad_to_base - 2)
        else:
            lead = " " * pad_to_base

        total_cells = (max_lane + 1) * lane_stride
        cells = [" "] * total_cells

        if endpoint_wire is not None:
            target_pos = endpoint_wire.lane * lane_stride + 1
            for c in range(0, target_pos):
                cells[c] = "─"

        for w in active_on_line:
            pos = w.lane * lane_stride + 1
            if idx == w.def_line:
                cells[pos] = "┐"
            elif idx == w.call_lines[-1]:
                cells[pos] = "┘"
            elif idx in w.call_lines:
                cells[pos] = "┤"
            else:
                cells[pos] = "┼" if cells[pos] == "─" else "│"

        out_lines.append((line + lead + "".join(cells)).rstrip())

    return "\n".join(out_lines) + "\n"


def render_ascii_view(source: str) -> str:
    """Render KKF as a pure 7-bit ASCII tree safe for legacy Windows CP932/CP437 consoles."""
    doc, diags = parse_cst(source)
    errors = [d for d in diags if d.severity == "ERROR"]
    if errors:
        raise KkfError(errors)

    lines: List[str] = ["root"]

    def emit(blocks: List[SyntaxBlock], prefix: str) -> None:
        non_trivia = [idx for idx, b in enumerate(blocks) if b.token.kind not in TRIVIA_KINDS]
        last_nt = non_trivia[-1] if non_trivia else -1
        for idx, blk in enumerate(blocks):
            tok = blk.token
            if tok.kind in TRIVIA_KINDS:
                continue
            is_last = idx == last_nt
            branch = "\\--" if is_last else "|--"
            cont = " " if is_last else "|"
            if tok.kind == "BOX_STRING":
                lines.append(f"{prefix}{branch} (multiline text)")
                for bl in (tok.box_value or "").split("\n"):
                    lines.append(f"{prefix}{cont}   | {bl}")
                continue
            tags: List[str] = []
            if tok.is_breaker:
                tags.append("DISABLED")
            if tok.is_required:
                tags.append("PROTECTED")
            if tok.is_optional:
                tags.append("NULLABLE")
            if tok.kind == "ARRAY_ITEM":
                tags.append("ITEM")
            tag_prefix = ("[" + ",".join(tags) + "] ") if tags else ""
            body = tok.rest.replace("──(", "->(").replace("◀──(", "<-(").replace("∅", "#null")
            comment = f"  # {tok.inline_comment}" if tok.inline_comment else ""
            lines.append(f"{prefix}{branch} {tag_prefix}{body}{comment}".rstrip())
            if blk.children:
                emit(blk.children, f"{prefix}{cont}   ")

    emit(doc.blocks, "  ")
    return "\n".join(lines) + "\n"


def render_linear_view(source: str) -> str:
    """Render KKF as flat, screen-reader-friendly key-path lines without box-drawing noise."""
    data, diags, doc = parse_kkf_with_diagnostics(source)
    errors = [d for d in diags if d.severity == "ERROR"]
    if errors:
        raise KkfError(errors)

    protected_paths = set()
    nullable_paths = set()

    def scan_flags(blocks: List[SyntaxBlock], prefix: Tuple[str, ...]) -> None:
        arr_idx = 0
        for blk in blocks:
            tok = blk.token
            if tok.kind in TRIVIA_KINDS or tok.is_breaker:
                continue
            if tok.kind == "ARRAY_ITEM":
                if blk.children:
                    scan_flags(blk.children, prefix + (f"[{arr_idx}]",))
                arr_idx += 1
            elif tok.kind == "BRANCH" and (blk.children or "◀──(" in tok.rest):
                cur = prefix + (_extract_key_name(tok.rest),)
                if tok.is_required:
                    protected_paths.add(cur)
                if tok.is_optional:
                    nullable_paths.add(cur)
                if blk.children:
                    scan_flags(blk.children, cur)

    scan_flags(doc.blocks, ())
    lines: List[str] = []

    def flatten(val: Any, path: Tuple[str, ...]) -> None:
        flags: List[str] = []
        if path in protected_paths:
            flags.append("protected")
        if path in nullable_paths:
            flags.append("nullable")
        flag_str = f" ({', '.join(flags)})" if flags else ""
        path_str = ".".join(path) if path else "root"

        if isinstance(val, dict):
            if not val:
                lines.append(f"{path_str} = {{}}{flag_str}")
                return
            if flags:
                lines.append(f"{path_str}: object{flag_str}")
            for k, v in val.items():
                flatten(v, path + (k,))
        elif isinstance(val, list):
            if not val:
                lines.append(f"{path_str} = []{flag_str}")
                return
            if flags:
                lines.append(f"{path_str}: array{flag_str}")
            for i, item in enumerate(val):
                flatten(item, path + (f"[{i}]",))
        else:
            val_str = "null" if val is None else json.dumps(json_safe_value(val), ensure_ascii=False, allow_nan=False)
            lines.append(f"{path_str} = {val_str}{flag_str}")

    flatten(data or {}, ())
    return "\n".join(lines) + "\n"


def render_view(source: str, *, mode: str = "wired") -> str:
    """Dispatch `kkf view` across 'wired', 'ascii', and 'linear' modes."""
    if mode == "wired":
        return render_wired_view(source)
    if mode == "ascii":
        return render_ascii_view(source)
    if mode == "linear":
        return render_linear_view(source)
    raise ValueError(f"Unknown view mode: {mode}")


def trace_references(source: str, label: Optional[str] = None) -> Dict[str, Any]:
    """Trace reference definitions and all active downstream call sites (blast radius)."""
    _, diags, doc = parse_kkf_with_diagnostics(source)
    errors = [d for d in diags if d.severity == "ERROR"]
    if errors:
        raise KkfError(errors)

    defs, calls = _collect_active_refs_from_cst(doc)
    selected = [label] if label is not None else list(defs.keys())
    result: Dict[str, Any] = {}
    for name in selected:
        if name not in defs:
            continue
        def_line, def_path = defs[name]
        targets = [
            {"line": c_line + 1, "path": c_path}
            for c_line, c_path in calls.get(name, [])
            if c_line > def_line
        ]
        result[name] = {
            "defined_at": {"line": def_line + 1, "path": def_path},
            "fanout": len(targets),
            "targets": targets,
        }
    return result


def render_trace_tree(trace: Dict[str, Any]) -> str:
    """Render reference blast-radius trace as a compact KKF-style impact tree."""
    if not trace:
        return "root\n  └┄ (no matching references)\n"
    lines = ["root"]
    items = list(trace.items())
    for idx, (label, info) in enumerate(items):
        is_last = idx == len(items) - 1
        branch = "└" if is_last else "├"
        cont = " " if is_last else "│"
        defn = info["defined_at"]
        targets = info["targets"]
        lines.append(f"  {branch} ({label}) ── {defn['path']} (L{defn['line']}) [fanout: {info['fanout']}]")
        if not targets:
            lines.append(f"  {cont}    └┄ (unused)")
        else:
            for t_idx, t in enumerate(targets):
                tb = "└" if t_idx == len(targets) - 1 else "├"
                lines.append(f"  {cont}    {tb} ◀── {t['path']} (L{t['line']})")
    return "\n".join(lines) + "\n"
