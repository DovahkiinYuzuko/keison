"""Verify kkf diff eliminates vertical-pipe cascading noise and catches ALL protected subtree mutations."""

import json
from pathlib import Path

from keison import diff_kkf, diff_values, render_diff_tree
from keison.cli import main


def test_semantic_diff_ignores_vertical_pipe_cascade() -> None:
    before = """\
┄ kkf: 0.3
root
  ├ server
  │    ├ host
  │    │    └ "192.168.1.10"
  │    └ port
  │         └ 80
  └ debug
       └ false
"""
    after = """\
┄ kkf: 0.3
root
  ├ server
  │    ├┄ added comment
  │    ├ host
  │    │    └ "192.168.1.10"
  │    └ port
  │         └ 80
  ├ debug
  │    └ false
  └ metrics
       └ true
"""
    entries = diff_kkf(before, after)
    assert len(entries) == 1
    assert entries[0].kind == "added"
    assert entries[0].path == ("metrics",)
    assert entries[0].new_value is True

    tree = render_diff_tree(entries)
    assert "[+] metrics" in tree
    assert "server" not in tree
    assert "debug" not in tree


DOC = '┄ kkf: 0.3\nroot\n  └ name\n       └ "keison"\n'


def test_empty_side_means_added_or_removed_file() -> None:
    added = diff_kkf("", DOC)
    assert [(e.kind, e.path, e.new_value) for e in added] == [("added", ("name",), "keison")]
    removed = diff_kkf(DOC, "  \n")
    assert [(e.kind, e.path, e.old_value) for e in removed] == [("removed", ("name",), "keison")]


def test_cli_git_external_diff_with_dev_null(tmp_path: Path, capsys) -> None:
    new_file = tmp_path / "new.kkf"
    new_file.write_text(DOC, encoding="utf-8")
    zero = "0" * 40
    assert main(["diff", "new.kkf", "/dev/null", zero, "100644", str(new_file), zero, "100644"]) == 0
    assert "[+] name" in capsys.readouterr().out
    assert main(["diff", "old.kkf", str(new_file), zero, "100644", "/dev/null", zero, "100644"]) == 0
    assert "[-] name" in capsys.readouterr().out


def test_lcs_array_prepend_middle_delete_swap_and_object_recurse() -> None:
    entries = diff_values({"ports": [80, 443]}, {"ports": [22, 80, 443]})
    assert [(e.kind, e.path, e.new_value) for e in entries] == [("added", ("ports", "[0]"), 22)]

    entries2 = diff_values({"ports": [22, 80, 443]}, {"ports": [22, 443]})
    assert [(e.kind, e.path, e.old_value) for e in entries2] == [("removed", ("ports", "[1]"), 80)]

    entries3 = diff_values({"ports": [80, 443]}, {"ports": [443, 80]})
    assert sorted(e.kind for e in entries3) == ["added", "removed"]

    before = {"users": [{"id": 1, "name": "A"}, {"id": 2, "name": "B"}]}
    after = {"users": [{"id": 1, "name": "A"}, {"id": 2, "name": "B-edited"}]}
    entries4 = diff_values(before, after)
    assert [(e.kind, e.path, e.old_value, e.new_value) for e in entries4] == [
        ("changed", ("users", "[1]", "name"), "B", "B-edited")
    ]


def test_protected_subtree_catches_added_array_item_and_added_object_key(tmp_path: Path) -> None:
    """Security regression: adding an item inside ┣ allowed_ips or key inside ┣ auth MUST trigger protected=True."""
    left = """\
┄ kkf: 0.3
root
  ┣ allowed_ips
  ┃    ╚══ "10.0.0.1"
  ┗ auth
       └ mode
            └ "strict"
"""
    right = """\
┄ kkf: 0.3
root
  ┣ allowed_ips
  ┃    ╠══ "10.0.0.1"
  ┃    ╚══ "0.0.0.0"
  ┗ auth
       ├ mode
       │    └ "strict"
       └ bypass_admin
            └ true
"""
    entries = diff_kkf(left, right)
    by_path = {e.path_str(): e for e in entries}
    assert by_path["allowed_ips.[1]"].kind == "added"
    assert by_path["allowed_ips.[1]"].protected is True
    assert by_path["auth.bypass_admin"].kind == "added"
    assert by_path["auth.bypass_admin"].protected is True

    lf = tmp_path / "l.kkf"
    rf = tmp_path / "r.kkf"
    lf.write_text(left, encoding="utf-8")
    rf.write_text(right, encoding="utf-8")
    assert main(["diff", "--fail-on-protected", str(lf), str(rf)]) == 1


def test_diff_json_output_is_strict_json_for_nan_and_inf(tmp_path: Path, capsys) -> None:
    lf = tmp_path / "l.kkf"
    rf = tmp_path / "r.kkf"
    lf.write_text("┄ kkf: 0.3\nroot\n  └ x\n       └ #inf\n", encoding="utf-8")
    rf.write_text("┄ kkf: 0.3\nroot\n  └ x\n       └ #nan\n", encoding="utf-8")
    assert main(["diff", "--json", str(lf), str(rf)]) == 0
    raw = capsys.readouterr().out
    parsed = json.loads(raw)
    assert parsed[0]["old"] == "#inf"
    assert parsed[0]["new"] == "#nan"
