"""Structured diagnostic model separating internal codes/params from rendered UI text."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List


@dataclass(frozen=True)
class Diagnostic:
    severity: str  # "ERROR" | "WARN"
    code: str
    line: int
    col: int = 0
    params: Dict[str, Any] = field(default_factory=dict)
    debug_info: str = ""

    def to_dict(self, title: str = "", help_text: str = "") -> Dict[str, Any]:
        return {
            "severity": self.severity,
            "code": self.code,
            "line": self.line,
            "col": self.col,
            "title": title,
            "help": help_text,
            "params": self.params,
        }


class KkfError(Exception):
    """Raised when one or more ERROR-level diagnostics occur during KKF parsing."""

    def __init__(self, diagnostics: List[Diagnostic]):
        self.diagnostics = diagnostics
        summary = "; ".join(f"{d.code}@L{d.line}" for d in diagnostics)
        super().__init__(summary)
