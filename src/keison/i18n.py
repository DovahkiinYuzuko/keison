"""Self-hosted <lang>.kkf i18n loader and user-vs-developer UI text renderer."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from keison.diagnostics import Diagnostic
from keison.evaluator import parse_kkf
from keison.lexer import display_width

LOCALES_DIR = Path(__file__).parent / "locales"

_BOOTSTRAP_FALLBACK: Dict[str, Dict[str, str]] = {
    "E001_ROOT": {"title": "Missing 'root' node", "help": "Start the document with 'root'."},
    "E002": {"title": "Duplicate key", "help": "Remove or rename the duplicate key."},
    "E003": {"title": "Inline value forbidden", "help": "Put the value on a child '└' line."},
    "CLI_FILE_NOT_FOUND": {"title": "File '{path}' was not found", "help": "Check the file path."},
    "CLI_NO_CHANGES": {"title": "(no semantic changes)", "help": ""},
}


class _SafeFormatDict(dict):
    """Non-throwing formatter dict (like FluentNone sentinel)."""

    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _safe_fmt(template: str, params: Dict[str, Any]) -> str:
    try:
        return template.format_map(_SafeFormatDict(params))
    except Exception:
        return template


@lru_cache(maxsize=8)
def load_catalog(lang: str) -> Tuple[Dict[str, Dict[str, str]], str]:
    """Load locales/<lang>.kkf using KEISON itself, with ordered fallback chain."""
    tried: List[str] = []
    for candidate in (lang, "en"):
        if candidate in tried:
            continue
        tried.append(candidate)
        path = LOCALES_DIR / f"{candidate}.kkf"
        if path.is_file():
            try:
                parsed = parse_kkf(path.read_text(encoding="utf-8"))
                if isinstance(parsed, dict):
                    return parsed, candidate
            except Exception:
                continue
    return _BOOTSTRAP_FALLBACK, "bootstrap"


def resolve_ui_message(code: str, params: Optional[Dict[str, Any]] = None, *, lang: str = "ja") -> Tuple[str, str, str]:
    """Resolve any catalog entry (diagnostic or CLI message) without ever raising."""
    catalog, source_locale = load_catalog(lang)
    entry = catalog.get(code)
    if not isinstance(entry, dict) and source_locale != "en":
        en_catalog, _ = load_catalog("en")
        entry = en_catalog.get(code)
        source_locale = "en"
    if not isinstance(entry, dict):
        entry = _BOOTSTRAP_FALLBACK.get(code, {"title": code, "help": ""})
        source_locale = "bootstrap"

    fmt_params = params or {}
    title = _safe_fmt(str(entry.get("title", code)), fmt_params)
    help_text = _safe_fmt(str(entry.get("help", "")), fmt_params)
    return title, help_text, source_locale


def resolve_message(diag: Diagnostic, lang: str = "ja") -> Tuple[str, str, str]:
    """Return (title, help_text, resolved_locale) for a Diagnostic without ever raising."""
    return resolve_ui_message(diag.code, diag.params, lang=lang)


def render_cli_error(
    code: str,
    params: Optional[Dict[str, Any]] = None,
    *,
    lang: str = "ja",
    debug: bool = False,
    debug_info: str = "",
) -> str:
    """Render a user-facing CLI error without leaking stack traces or implementation stack."""
    title, help_text, locale_src = resolve_ui_message(code, params, lang=lang)
    out = [f"Error: {title}"]
    if help_text:
        out.append(f"  help: {help_text}")
    if debug:
        out.append(f"  [debug] code={code} locale={locale_src} params={params!r} info={debug_info!r}")
    return "\n".join(out)


def _caret_padding(src_line: str, col: int) -> str:
    pad: List[str] = []
    for ch in src_line[:col]:
        if ch == "\t":
            pad.append("\t")
        else:
            pad.append(" " * display_width(ch))
    if col > len(src_line):
        pad.append(" " * (col - len(src_line)))
    return "".join(pad)


def render_diagnostic(
    diag: Diagnostic,
    source_lines: List[str],
    *,
    lang: str = "ja",
    filename: str = "<input>",
    debug: bool = False,
) -> str:
    """
    Render a diagnostic with strict separation between user-facing guidance and developer internals:
    - Default (debug=False): title above exact user source line, concrete help below. No internal jargon.
    - Opt-in (debug=True): appends internal code, column, params, locale source, and debug_info.
    """
    title, help_text, locale_src = resolve_message(diag, lang=lang)
    sev_label = "Error" if diag.severity == "ERROR" else "Warning"
    out = [f"{sev_label} ({filename}:{diag.line}): {title}"]

    if 1 <= diag.line <= len(source_lines):
        src_line = source_lines[diag.line - 1]
        out.append(f"  {diag.line:>4} | {src_line}")
        if diag.col >= 0:
            out.append(f"       | {_caret_padding(src_line, diag.col)}^")

    if help_text:
        out.append(f"  help: {help_text}")

    if debug:
        out.append(
            f"  [debug] code={diag.code} col={diag.col} locale={locale_src} "
            f"params={diag.params!r} info={diag.debug_info!r}"
        )

    return "\n".join(out)
