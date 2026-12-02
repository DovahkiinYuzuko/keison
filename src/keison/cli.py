"""KEISON (.kkf) v1.0.3 CLI (parse, lint, fmt, diff, view, trace, doc)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import List, Optional

from keison.diagnostics import Diagnostic
from keison.diff import diff_kkf, json_safe_value, render_diff_tree
from keison.doc import render_doc_markdown
from keison.evaluator import parse_kkf_with_diagnostics
from keison.formatter import format_cst, format_kkf
from keison.i18n import LOCALES_DIR, render_cli_error, render_diagnostic, resolve_message, resolve_ui_message
from keison.view import render_trace_tree, render_view, trace_references


class _CliInputError(Exception):
    def __init__(self, code: str, params: dict, debug_info: str = ""):
        self.code = code
        self.params = params
        self.debug_info = debug_info
        super().__init__(code)


def _build_parser() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--lang", default=argparse.SUPPRESS, help="Message language (ja, en)")
    common.add_argument("--debug", action="store_true", default=argparse.SUPPRESS, help=argparse.SUPPRESS)
    common.add_argument("--json", dest="as_json", action="store_true", default=argparse.SUPPRESS, help="Emit JSON output")

    p = argparse.ArgumentParser(prog="kkf", description="KEISON (.kkf) CLI", parents=[common])

    sub = p.add_subparsers(dest="cmd", required=True, metavar="{parse,lint,fmt,diff,view,trace,doc}")

    p_parse = sub.add_parser("parse", parents=[common], help="Parse a .kkf file into JSON")
    p_parse.add_argument("file", help="Path to .kkf file (or '-' for stdin)")

    p_lint = sub.add_parser("lint", parents=[common], help="Check a .kkf file for errors and warnings")
    p_lint.add_argument("file", help="Path to .kkf file (or '-' for stdin)")

    p_fmt = sub.add_parser("fmt", parents=[common], help="Format .kkf (preserving comments/wires) or convert .json to .kkf")
    p_fmt.add_argument("--from-json", action="store_true", help="Treat input as JSON even when reading from stdin")
    p_fmt.add_argument("file", help="Path to .kkf or .json file (or '-' for stdin)")

    p_diff = sub.add_parser("diff", parents=[common], help="Show semantic diff between two .kkf files")
    p_diff.add_argument("--index-diff", action="store_true", help="Compare arrays by index instead of LCS")
    p_diff.add_argument("--fail-on-protected", action="store_true", help="Exit 1 if any Protected (┣/┗) subtree changed")
    p_diff.add_argument("files", nargs="+", help="Two .kkf files (or 7 git external diff args)")

    p_view = sub.add_parser("view", parents=[common], help="Render .kkf (or JSON) with jump wires, ASCII, or screen-reader linear mode")
    p_view.add_argument("--mode", choices=("wired", "ascii", "linear"), default="wired", help="Display mode: wired, ascii, or linear")
    p_view.add_argument("--from-json", action="store_true", help="Project a JSON file into KEISON view directly")
    p_view.add_argument("file", help="Path to .kkf or .json file (or '-' for stdin)")

    p_trace = sub.add_parser("trace", parents=[common], help="Trace blast radius of ──(LABEL) references")
    p_trace.add_argument("--label", default=None, help="Specific reference label to trace")
    p_trace.add_argument("file", help="Path to .kkf file (or '-' for stdin)")

    p_doc = sub.add_parser("doc", parents=[common], help="Generate a Markdown configuration reference table from .kkf")
    p_doc.add_argument("file", help="Path to .kkf file (or '-' for stdin)")

    # Hidden developer-only subcommand (follows user-vs-developer UI text boundary)
    sub.add_parser("check-locales", parents=[common])
    return p


def _read_input(path_str: str) -> str:
    if path_str == "-":
        return sys.stdin.read()
    try:
        return Path(path_str).read_text(encoding="utf-8")
    except FileNotFoundError as exc:
        raise _CliInputError("CLI_FILE_NOT_FOUND", {"path": path_str}, repr(exc)) from exc
    except (IsADirectoryError, PermissionError, OSError) as exc:
        raise _CliInputError("CLI_FILE_UNREADABLE", {"path": path_str}, repr(exc)) from exc
    except UnicodeDecodeError as exc:
        raise _CliInputError("CLI_INVALID_UTF8", {"path": path_str}, repr(exc)) from exc


_NULL_DEVICE_PATHS = frozenset({"/dev/null", "nul", "NUL"})


def _read_diff_side(path_str: str) -> str:
    if path_str in _NULL_DEVICE_PATHS:
        return ""
    return _read_input(path_str)


def _emit_diagnostics(diags: List[Diagnostic], lines: List[str], *, lang: str, filename: str, debug: bool) -> None:
    for d in diags:
        print(render_diagnostic(d, lines, lang=lang, filename=filename, debug=debug), file=sys.stderr)


def _parse_json_object(text: str, path_str: str) -> dict:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise _CliInputError("CLI_INVALID_JSON", {"path": path_str}, str(exc)) from exc
    if not isinstance(data, dict):
        raise _CliInputError("CLI_JSON_ROOT_OBJECT", {"path": path_str}, f"got {type(data).__name__}")
    return data


def _dispatch(args: argparse.Namespace) -> int:
    if args.cmd == "check-locales":
        ok = True
        for path in sorted(LOCALES_DIR.glob("*.kkf")):
            _, diags, doc = parse_kkf_with_diagnostics(path.read_text(encoding="utf-8"))
            errors = [d for d in diags if d.severity == "ERROR"]
            if errors:
                ok = False
                _emit_diagnostics(errors, doc.lines, lang="en", filename=path.name, debug=args.debug)
            else:
                print(f"OK: {path.name}")
        return 0 if ok else 1

    if args.cmd == "parse":
        text = _read_input(args.file)
        data, diags, doc = parse_kkf_with_diagnostics(text)
        errors = [d for d in diags if d.severity == "ERROR"]
        if errors:
            _emit_diagnostics(errors, doc.lines, lang=args.lang, filename=args.file, debug=args.debug)
            return 1
        print(json.dumps(json_safe_value(data), ensure_ascii=False, indent=2, allow_nan=False))
        return 0

    if args.cmd == "lint":
        text = _read_input(args.file)
        _, diags, doc = parse_kkf_with_diagnostics(text)
        if args.as_json:
            payload = []
            for d in diags:
                title, help_text, _ = resolve_message(d, lang=args.lang)
                payload.append(d.to_dict(title=title, help_text=help_text))
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            _emit_diagnostics(diags, doc.lines, lang=args.lang, filename=args.file, debug=args.debug)
        return 1 if any(d.severity == "ERROR" for d in diags) else 0

    if args.cmd == "fmt":
        text = _read_input(args.file)
        is_json = args.from_json or (args.file != "-" and Path(args.file).suffix.lower() == ".json")
        if is_json:
            data = _parse_json_object(text, args.file)
            print(format_kkf(data), end="")
            return 0
        _, diags, doc = parse_kkf_with_diagnostics(text)
        errors = [d for d in diags if d.severity == "ERROR"]
        if errors:
            _emit_diagnostics(errors, doc.lines, lang=args.lang, filename=args.file, debug=args.debug)
            return 1
        print(format_cst(doc), end="")
        return 0

    if args.cmd == "view":
        text = _read_input(args.file)
        is_json = args.from_json or (args.file != "-" and Path(args.file).suffix.lower() == ".json")
        if is_json:
            data = _parse_json_object(text, args.file)
            text = format_kkf(data)
        else:
            _, diags, doc = parse_kkf_with_diagnostics(text)
            errors = [d for d in diags if d.severity == "ERROR"]
            if errors:
                _emit_diagnostics(errors, doc.lines, lang=args.lang, filename=args.file, debug=args.debug)
                return 1
        print(render_view(text, mode=args.mode), end="")
        return 0

    if args.cmd == "trace":
        text = _read_input(args.file)
        _, diags, doc = parse_kkf_with_diagnostics(text)
        errors = [d for d in diags if d.severity == "ERROR"]
        if errors:
            _emit_diagnostics(errors, doc.lines, lang=args.lang, filename=args.file, debug=args.debug)
            return 1
        trace = trace_references(text, label=args.label)
        if args.label is not None and not trace:
            print(render_cli_error("CLI_LABEL_NOT_FOUND", {"label": args.label}, lang=args.lang, debug=args.debug), file=sys.stderr)
            return 1
        if args.as_json:
            print(json.dumps(trace, ensure_ascii=False, indent=2))
        else:
            print(render_trace_tree(trace), end="")
        return 0

    if args.cmd == "doc":
        text = _read_input(args.file)
        _, diags, doc = parse_kkf_with_diagnostics(text)
        errors = [d for d in diags if d.severity == "ERROR"]
        if errors:
            _emit_diagnostics(errors, doc.lines, lang=args.lang, filename=args.file, debug=args.debug)
            return 1
        title = "Reference: <stdin>" if args.file == "-" else f"Reference: {Path(args.file).name}"
        print(render_doc_markdown(text, title=title), end="")
        return 0

    if args.cmd == "diff":
        if len(args.files) == 2:
            left_path, right_path = args.files[0], args.files[1]
        elif len(args.files) == 7:
            left_path, right_path = args.files[1], args.files[4]
        else:
            print(render_cli_error("CLI_DIFF_ARGS", {}, lang=args.lang, debug=args.debug), file=sys.stderr)
            return 2

        left_text = _read_diff_side(left_path)
        right_text = _read_diff_side(right_path)

        # Validate both sides first so parse errors render with full user-facing diagnostics
        if left_text.strip():
            _, l_diags, l_doc = parse_kkf_with_diagnostics(left_text)
            l_errs = [d for d in l_diags if d.severity == "ERROR"]
            if l_errs:
                _emit_diagnostics(l_errs, l_doc.lines, lang=args.lang, filename=left_path, debug=args.debug)
                return 1
        if right_text.strip():
            _, r_diags, r_doc = parse_kkf_with_diagnostics(right_text)
            r_errs = [d for d in r_diags if d.severity == "ERROR"]
            if r_errs:
                _emit_diagnostics(r_errs, r_doc.lines, lang=args.lang, filename=right_path, debug=args.debug)
                return 1

        entries = diff_kkf(left_text, right_text, use_lcs=not args.index_diff)
        if args.as_json:
            print(json.dumps([e.to_dict() for e in entries], ensure_ascii=False, indent=2, allow_nan=False))
        else:
            no_changes_label, _, _ = resolve_ui_message("CLI_NO_CHANGES", lang=args.lang)
            print(render_diff_tree(entries, no_changes_label=no_changes_label), end="")

        protected_hits = [e for e in entries if e.protected]
        if args.fail_on_protected and protected_hits:
            paths = ", ".join(e.path_str() for e in protected_hits)
            print(
                render_cli_error("CLI_PROTECTED_CHANGED", {"paths": paths}, lang=args.lang, debug=args.debug),
                file=sys.stderr,
            )
            return 1
        return 0

    return 2


def main(argv: Optional[List[str]] = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if not hasattr(args, "lang"):
        args.lang = "ja"
    if not hasattr(args, "debug"):
        args.debug = False
    if not hasattr(args, "as_json"):
        args.as_json = False

    try:
        return _dispatch(args)
    except _CliInputError as exc:
        print(
            render_cli_error(exc.code, exc.params, lang=args.lang, debug=args.debug, debug_info=exc.debug_info),
            file=sys.stderr,
        )
        return 1


if __name__ == "__main__":
    sys.exit(main())
