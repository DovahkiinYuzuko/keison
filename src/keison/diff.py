"""Structure-aware semantic diff for KEISON (.kkf) with LCS array alignment and Protected (┣/┗) checks."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Dict, List, Set, Tuple

from keison.cst import DocumentCST, SyntaxBlock
from keison.diagnostics import KkfError
from keison.evaluator import parse_kkf, parse_kkf_with_diagnostics
from keison.parser import TRIVIA_KINDS

DEFAULT_LCS_LIMIT = 200


def json_safe_value(val: Any) -> Any:
    """Convert non-finite floats (NaN/Inf) into strict-JSON-safe KKF tokens."""
    if isinstance(val, float):
        if math.isnan(val):
            return "#nan"
        if math.isinf(val):
            return "#inf" if val > 0 else "#-inf"
        return val
    if isinstance(val, list):
        return [json_safe_value(v) for v in val]
    if isinstance(val, dict):
        return {k: json_safe_value(v) for k, v in val.items()}
    return val


@dataclass(frozen=True)
class DiffEntry:
    kind: str  # "added" | "removed" | "changed"
    path: Tuple[str, ...]
    old_value: Any = None
    new_value: Any = None
    protected: bool = False

    def path_str(self) -> str:
        return ".".join(self.path) if self.path else "root"

    def to_dict(self) -> Dict[str, Any]:
        d: Dict[str, Any] = {
            "kind": self.kind,
            "path": list(self.path),
            "old": json_safe_value(self.old_value),
            "new": json_safe_value(self.new_value),
        }
        if self.protected:
            d["protected"] = True
        return d


def _values_equal(a: Any, b: Any) -> bool:
    if type(a) is not type(b):
        return False
    if isinstance(a, float) and math.isnan(a) and math.isnan(b):
        return True
    if isinstance(a, list):
        return len(a) == len(b) and all(_values_equal(x, y) for x, y in zip(a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(_values_equal(a[k], b[k]) for k in a)
    return a == b


def _lcs_matches(left: List[Any], right: List[Any]) -> List[Tuple[int, int]]:
    """Compute Longest Common Subsequence index pairs using _values_equal()."""
    n, m = len(left), len(right)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            if _values_equal(left[i], right[j]):
                dp[i][j] = 1 + dp[i + 1][j + 1]
            else:
                dp[i][j] = dp[i + 1][j] if dp[i + 1][j] >= dp[i][j + 1] else dp[i][j + 1]

    pairs: List[Tuple[int, int]] = []
    i = j = 0
    while i < n and j < m:
        if _values_equal(left[i], right[j]):
            pairs.append((i, j))
            i += 1
            j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            i += 1
        else:
            j += 1
    return pairs


def _diff_list_index(left: List[Any], right: List[Any], path: Tuple[str, ...], use_lcs: bool, lcs_limit: int) -> List[DiffEntry]:
    entries: List[DiffEntry] = []
    max_len = max(len(left), len(right))
    for i in range(max_len):
        child_path = path + (f"[{i}]",)
        if i >= len(left):
            entries.append(DiffEntry("added", child_path, new_value=right[i]))
        elif i >= len(right):
            entries.append(DiffEntry("removed", child_path, old_value=left[i]))
        else:
            entries.extend(diff_values(left[i], right[i], child_path, use_lcs=use_lcs, lcs_limit=lcs_limit))
    return entries


def _diff_list_lcs(left: List[Any], right: List[Any], path: Tuple[str, ...], lcs_limit: int) -> List[DiffEntry]:
    if len(left) > lcs_limit or len(right) > lcs_limit:
        return _diff_list_index(left, right, path, use_lcs=True, lcs_limit=lcs_limit)

    matches = _lcs_matches(left, right)
    matches.append((len(left), len(right)))

    entries: List[DiffEntry] = []
    li = ri = 0
    for ml, mr in matches:
        rem_slice = list(range(li, ml))
        add_slice = list(range(ri, mr))

        paired = min(len(rem_slice), len(add_slice))
        for k in range(paired):
            l_idx = rem_slice[k]
            r_idx = add_slice[k]
            l_val = left[l_idx]
            r_val = right[r_idx]
            child_path = path + (f"[{r_idx}]",)
            if isinstance(l_val, dict) and isinstance(r_val, dict):
                entries.extend(diff_values(l_val, r_val, child_path, use_lcs=True, lcs_limit=lcs_limit))
            else:
                entries.append(DiffEntry("changed", child_path, old_value=l_val, new_value=r_val))

        for k in range(paired, len(rem_slice)):
            l_idx = rem_slice[k]
            entries.append(DiffEntry("removed", path + (f"[{l_idx}]",), old_value=left[l_idx]))

        for k in range(paired, len(add_slice)):
            r_idx = add_slice[k]
            entries.append(DiffEntry("added", path + (f"[{r_idx}]",), new_value=right[r_idx]))

        li = ml + 1
        ri = mr + 1

    return entries


def diff_values(
    left: Any,
    right: Any,
    path: Tuple[str, ...] = (),
    *,
    use_lcs: bool = True,
    lcs_limit: int = DEFAULT_LCS_LIMIT,
) -> List[DiffEntry]:
    """Compute structural differences between two parsed KKF values."""
    entries: List[DiffEntry] = []

    if isinstance(left, dict) and isinstance(right, dict):
        all_keys = list(left.keys()) + [k for k in right.keys() if k not in left]
        for k in all_keys:
            child_path = path + (k,)
            if k not in left:
                entries.append(DiffEntry("added", child_path, new_value=right[k]))
            elif k not in right:
                entries.append(DiffEntry("removed", child_path, old_value=left[k]))
            else:
                entries.extend(diff_values(left[k], right[k], child_path, use_lcs=use_lcs, lcs_limit=lcs_limit))
        return entries

    if isinstance(left, list) and isinstance(right, list):
        if use_lcs:
            return _diff_list_lcs(left, right, path, lcs_limit=lcs_limit)
        return _diff_list_index(left, right, path, use_lcs=False, lcs_limit=lcs_limit)

    if not _values_equal(left, right):
        entries.append(DiffEntry("changed", path, old_value=left, new_value=right))
    return entries


def _extract_key_name(rest: str) -> str:
    s = rest.strip()
    if s.startswith('"'):
        end = 1
        esc = False
        while end < len(s):
            if esc:
                esc = False
            elif s[end] == "\\":
                esc = True
            elif s[end] == '"':
                break
            end += 1
        try:
            return json.loads(s[: end + 1])
        except json.JSONDecodeError:
            return s
    return s.split(None, 1)[0] if s else ""


def extract_protected_paths(doc: DocumentCST) -> Set[Tuple[str, ...]]:
    """Collect all key paths marked with Protected thick branches (┣ / ┗) in active subtrees."""
    protected: Set[Tuple[str, ...]] = set()

    def walk(blocks: List[SyntaxBlock], prefix: Tuple[str, ...]) -> None:
        arr_idx = 0
        for blk in blocks:
            tok = blk.token
            if tok.kind in TRIVIA_KINDS or tok.is_breaker:
                continue
            if tok.kind == "ARRAY_ITEM":
                child_prefix = prefix + (f"[{arr_idx}]",)
                arr_idx += 1
                if blk.children:
                    walk(blk.children, child_prefix)
            elif tok.kind == "BRANCH":
                if not blk.children and "◀──(" not in tok.rest:
                    continue  # value leaf
                key = _extract_key_name(tok.rest)
                cur_path = prefix + (key,)
                if tok.is_required:
                    protected.add(cur_path)
                if blk.children:
                    walk(blk.children, cur_path)

    walk(doc.blocks, ())
    return protected


def _is_under_protected(entry_path: Tuple[str, ...], protected_paths: Set[Tuple[str, ...]]) -> bool:
    for p in protected_paths:
        if len(entry_path) >= len(p) and entry_path[: len(p)] == p:
            return True
    return False


def diff_kkf(
    left_source: str,
    right_source: str,
    *,
    use_lcs: bool = True,
    lcs_limit: int = DEFAULT_LCS_LIMIT,
) -> List[DiffEntry]:
    """Parse two KKF documents, compute semantic diff, and tag ALL Protected (┣/┗) violations
    including added keys/elements under a protected subtree."""
    if left_source.strip():
        left_data, left_diags, left_doc = parse_kkf_with_diagnostics(left_source)
        left_errs = [d for d in left_diags if d.severity == "ERROR"]
        if left_errs:
            raise KkfError(left_errs)
        protected_paths = extract_protected_paths(left_doc)
    else:
        left_data = {}
        protected_paths = set()

    right_data = parse_kkf(right_source) if right_source.strip() else {}

    raw_entries = diff_values(left_data or {}, right_data, use_lcs=use_lcs, lcs_limit=lcs_limit)
    tagged: List[DiffEntry] = []
    for e in raw_entries:
        is_prot = e.kind in ("added", "changed", "removed") and _is_under_protected(e.path, protected_paths)
        tagged.append(DiffEntry(e.kind, e.path, e.old_value, e.new_value, protected=is_prot))
    return tagged


def _compact(val: Any) -> str:
    if val is None:
        return "∅"
    if isinstance(val, float):
        if math.isnan(val):
            return "#nan"
        if math.isinf(val):
            return "#inf" if val > 0 else "#-inf"
    return json.dumps(json_safe_value(val), ensure_ascii=False, allow_nan=False)


def render_diff_tree(entries: List[DiffEntry], *, no_changes_label: str = "(no semantic changes)") -> str:
    """Render semantic diff entries as a clean, pipe-noise-free KKF-style tree."""
    if not entries:
        return f"root\n  └┄ {no_changes_label}\n"

    lines = ["root"]
    for idx, e in enumerate(entries):
        is_last = idx == len(entries) - 1
        branch = "└" if is_last else "├"
        cont = " " if is_last else "│"
        marker = {"added": "+", "removed": "-", "changed": "~"}[e.kind]
        prot_suffix = " ┄┄ [PROTECTED]" if e.protected else ""
        lines.append(f"  {branch} [{marker}] {e.path_str()}{prot_suffix}")
        if e.kind == "added":
            lines.append(f"  {cont}    └ + {_compact(e.new_value)}")
        elif e.kind == "removed":
            lines.append(f"  {cont}    └ - {_compact(e.old_value)}")
        else:
            lines.append(f"  {cont}    ├ - {_compact(e.old_value)}")
            lines.append(f"  {cont}    └ + {_compact(e.new_value)}")
    return "\n".join(lines) + "\n"
