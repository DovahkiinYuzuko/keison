"""Immutable Concrete Syntax Tree (CST) and token representations for KEISON (.kkf)."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple


@dataclass(frozen=True)
class LineToken:
    line_no: int
    raw: str
    col: int
    kind: str  # "BRANCH" | "ARRAY_ITEM" | "COMMENT" | "DOC_BOX" | "BOX_STRING"
    branch: str = ""
    rest: str = ""
    is_final: bool = False
    is_required: bool = False
    is_optional: bool = False
    is_breaker: bool = False
    prefix: str = ""
    inline_comment: Optional[str] = None
    box_value: Optional[str] = None
    doc_box_lines: Tuple[str, ...] = ()


@dataclass(frozen=True)
class SyntaxBlock:
    token: LineToken
    children: List[SyntaxBlock] = field(default_factory=list)


@dataclass(frozen=True)
class DocumentCST:
    meta: Dict[str, str]
    blocks: List[SyntaxBlock]
    lines: List[str]
