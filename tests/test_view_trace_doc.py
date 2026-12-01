"""Behavioral tests for `kkf view` (wired/ascii/linear/from-json), `kkf trace`, and `kkf doc`."""

import json
from pathlib import Path

from keison import (
    extract_doc_rows,
    render_ascii_view,
    render_doc_markdown,
    render_linear_view,
    render_wired_view,
    trace_references,
)
from keison.cli import main as cli_main
from keison.lexer import display_width

SAMPLES = Path(__file__).parent.parent / "samples"


def test_wired_view_draws_jump_wire_and_ignores_broken_subtree_and_box_string() -> None:
    src = """\
┄ kkf: 0.3
root
  ├× dead_parent
  │    └ secret ──(S)
  │         └ 1
  └ note
       ┌──────────────┐
       │ see ◀──(S)   │
       └──────────────┘
"""
    wired = render_wired_view(src)
    # Must NOT draw any right-margin jump wire for dead/box pseudo-references
    assert wired == src


def test_wired_view_reuses_lanes_for_non_overlapping_references() -> None:
    src = """\
┄ kkf: 0.3
root
  ├ a ──(A)
  │    └ 1
  ├ a_use ◀──(A)
  ├ b ──(B)
  │    └ 2
  └ b_use ◀──(B)
"""
    wired = render_wired_view(src).splitlines()
    # Both A and B should share lane 0, so the column of '┐' must be identical
    cols = [display_width(l[: l.rindex("┐")]) for l in wired if "┐" in l]
    assert len(cols) == 2
    assert cols[0] == cols[1]


def test_ascii_and_linear_views_remove_unicode_box_drawing_noise() -> None:
    src = (SAMPLES / "ci_pipeline.kkf").read_text(encoding="utf-8")

    ascii_out = render_ascii_view(src)
    assert all(ord(ch) < 128 for ch in ascii_out if ch not in src)
    assert "[PROTECTED] deploy_secret" in ascii_out
    assert "[DISABLED] debug_shell" in ascii_out

    linear_out = render_linear_view(src)
    for box_ch in ("├", "└", "│", "┣", "╠", "┌"):
        assert box_ch not in linear_out
    assert 'deploy_secret = "env:PROD_DEPLOY_TOKEN" (protected)' in linear_out
    assert "release_job.dry_run_tag = null (nullable)" in linear_out
    assert "debug_shell" not in linear_out


def test_trace_references_reports_exact_blast_radius(capsys) -> None:
    ci_path = str(SAMPLES / "ci_pipeline.kkf")
    src = Path(ci_path).read_text(encoding="utf-8")
    tr = trace_references(src, label="IMG")
    assert tr["IMG"]["fanout"] == 2
    assert [t["path"] for t in tr["IMG"]["targets"]] == ["test_job.image", "release_job.image"]

    assert cli_main(["trace", "--label", "IMG", "--json", ci_path]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["IMG"]["fanout"] == 2


def test_doc_generator_recurses_into_array_of_objects_and_escapes_pipes() -> None:
    src = """\
┄ kkf: 0.3
root
  └ services
       ╚══
            ├ name
            │    └ "a|b"
            └ port
                 └ 8080
"""
    rows = extract_doc_rows(src)
    by_path = {r.path: r for r in rows}
    assert "services.[0].name" in by_path
    assert "services.[0].port" in by_path
    md = render_doc_markdown(src)
    assert r'`"a\|b"`' in md


def test_cli_view_from_json_projects_json_directly(capsys) -> None:
    json_path = str(SAMPLES / "sample.json")
    assert cli_main(["view", "--from-json", "--mode", "linear", json_path]) == 0
    out = capsys.readouterr().out
    assert " = " in out
