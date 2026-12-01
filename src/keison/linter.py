"""Linter entrypoint running structural and semantic checks over KEISON (.kkf)."""

from __future__ import annotations

from typing import List

from keison.diagnostics import Diagnostic
from keison.evaluator import parse_kkf_with_diagnostics


def lint_kkf(source: str) -> List[Diagnostic]:
    """Return all ERROR and WARN diagnostics for a KKF document."""
    _, diags, _ = parse_kkf_with_diagnostics(source)
    return diags
