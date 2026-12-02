#!/usr/bin/env python3
"""Cross-platform release helper for KEISON (.kkf / KEISON Kouzouka Format).

Updates pyproject.toml version and KEISON v<version> references across tracked
docs/source, runs pytest, commits, tags v<version>, and pushes to origin.

Works regardless of where this script is placed inside the repository (detects
repo root via `git rev-parse --show-toplevel`).

Examples:
    python tools/release.py 1.0.3 --dry-run
    python tools/release.py 1.0.3
    python tools/release.py v1.0.3 --no-push
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from pathlib import Path

TARGET_FILES = [
    "pyproject.toml",
    "README.md",
    "SPEC.md",
    "grammar/kkf.lark",
    "src/keison/__init__.py",
    "src/keison/cli.py",
    "src/keison/evaluator.py",
    "src/keison/lexer.py",
    "src/keison/formatter.py",
]

VERSION_RE = re.compile(r"^\d+\.\d+\.\d+(?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?$")
PYPROJECT_VERSION_RE = re.compile(r'(?m)^version\s*=\s*"([^"]+)"')
KEISON_VERSION_RE = re.compile(
    r"(KEISON[^\n]*?(?<![0-9A-Za-z._-]))v(\d+\.\d+\.\d+(?:[a-zA-Z0-9.-]*[a-zA-Z0-9])?)(?![0-9A-Za-z_-])"
)


def run_git(repo_root: Path, *args: str, capture: bool = False) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=repo_root,
        check=False,
        text=True,
        encoding="utf-8",
        capture_output=capture,
    )


def find_repo_root() -> Path:
    proc = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        check=False,
        text=True,
        encoding="utf-8",
        capture_output=True,
    )
    if proc.returncode != 0 or not proc.stdout.strip():
        raise SystemExit("ERROR: Git リポジトリ内で実行してください。")
    return Path(proc.stdout.strip()).resolve()


def replace_versions(rel: str, text: str, new_ver: str) -> tuple[str, int, list[str]]:
    """Update version strings in a target file regardless of prior version drift.

    Returns (updated_text, match_count, found_versions).
    """
    updated = text
    match_count = 0
    found_versions: list[str] = []

    if rel == "pyproject.toml":
        def _repl_pyproject(m: re.Match[str]) -> str:
            nonlocal match_count
            match_count += 1
            found_versions.append(m.group(1))
            return f'version = "{new_ver}"'

        updated = PYPROJECT_VERSION_RE.sub(_repl_pyproject, updated, count=1)

    def _repl_keison(m: re.Match[str]) -> str:
        nonlocal match_count
        match_count += 1
        found_versions.append(f"v{m.group(2)}")
        return f"{m.group(1)}v{new_ver}"

    updated = KEISON_VERSION_RE.sub(_repl_keison, updated)
    return updated, match_count, found_versions


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Bump KEISON version across files, run tests, commit, tag v<version>, and push."
    )
    parser.add_argument("version", help="New version (e.g. 1.0.3 or v1.0.3)")
    parser.add_argument("--dry-run", action="store_true", help="Preview changes without modifying files or git")
    parser.add_argument("--no-push", action="store_true", help="Create commit and tag locally without pushing")
    parser.add_argument("--skip-tests", action="store_true", help="Skip running pytest before committing")
    args = parser.parse_args(argv)

    repo_root = find_repo_root()

    new_ver = re.sub(r"^[vV]", "", args.version.strip())
    if not VERSION_RE.match(new_ver):
        print(f"ERROR: バージョン形式が不正です: '{args.version}'（例: 1.0.3 または v1.0.3）", file=sys.stderr)
        return 1
    tag_name = f"v{new_ver}"

    # Check clean working tree (ignore this script itself if untracked)
    try:
        self_rel = Path(__file__).resolve().relative_to(repo_root).as_posix()
    except ValueError:
        self_rel = ""

    status = run_git(repo_root, "status", "--porcelain", capture=True)
    dirty = []
    for line in status.stdout.splitlines():
        if not line.strip():
            continue
        rel_path = line[3:].strip().strip('"').replace("\\", "/")
        if self_rel and rel_path == self_rel:
            continue
        dirty.append(line)

    if dirty and not args.dry_run:
        print("ERROR: 作業ツリーに未コミットの変更があります。先に commit / stash してください。", file=sys.stderr)
        for line in dirty:
            print(f"  {line}", file=sys.stderr)
        return 1

    # Check duplicate tag
    existing_tag = run_git(repo_root, "tag", "-l", tag_name, capture=True).stdout.strip()
    if existing_tag:
        print(f"ERROR: タグ '{tag_name}' は既に存在します。", file=sys.stderr)
        return 1

    # Read current version from pyproject.toml
    pyproject_path = repo_root / "pyproject.toml"
    pyproject_text = pyproject_path.read_text(encoding="utf-8")
    m = PYPROJECT_VERSION_RE.search(pyproject_text)
    if not m:
        print("ERROR: pyproject.toml から現在の version を読み取れませんでした。", file=sys.stderr)
        return 1
    old_ver = m.group(1)

    if old_ver == new_ver:
        print(f"ERROR: 現在のバージョン ({old_ver}) と同じです。", file=sys.stderr)
        return 1

    print(f"バージョン更新: {old_ver} -> {new_ver} (タグ: {tag_name})")

    changed_files: list[str] = []

    for rel in TARGET_FILES:
        full_path = repo_root / rel
        if not full_path.is_file():
            print(f"  [WARN] ファイルが見つかりません: {rel}", file=sys.stderr)
            continue

        orig = full_path.read_text(encoding="utf-8")
        updated, match_count, found_versions = replace_versions(rel, orig, new_ver)

        if match_count == 0:
            print(f"  [WARN] バージョン表記が見つかりませんでした: {rel}", file=sys.stderr)
            continue

        if updated != orig:
            changed_files.append(rel)
            unique_from = ", ".join(dict.fromkeys(found_versions))
            if args.dry_run:
                print(f"  [DryRun] UPDATE: {rel} ({unique_from} -> v{new_ver})")
            else:
                # Always write UTF-8 (no BOM) with LF line endings
                full_path.write_text(updated.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
                print(f"  [OK] {rel} ({unique_from} -> v{new_ver})")

    if not changed_files:
        print("ERROR: 置換対象が見つかりませんでした。", file=sys.stderr)
        return 1

    if args.dry_run:
        print(f"[DryRun] 以上の {len(changed_files)} ファイルを更新し、タグ '{tag_name}' を作成する予定です。")
        return 0

    if not args.skip_tests:
        print("\nテストを実行しています...")
        test_proc = subprocess.run([sys.executable, "-m", "pytest", "-q"], cwd=repo_root)
        if test_proc.returncode != 0:
            print("ERROR: テストが失敗したためリリースを中止しました（ファイル変更は作業ツリーに残っています）。", file=sys.stderr)
            return test_proc.returncode

    if run_git(repo_root, "add", "--", *changed_files).returncode != 0:
        return 1
    if run_git(repo_root, "commit", "-m", f"Bump version to {new_ver}").returncode != 0:
        return 1
    if run_git(repo_root, "tag", tag_name).returncode != 0:
        return 1

    print(f"\nコミットとタグ '{tag_name}' を作成しました。")

    if args.no_push:
        print("(--no-push 指定のため push はスキップしました。公開時は以下を実行してください)")
        print(f"  git push && git push origin {tag_name}")
        return 0

    if run_git(repo_root, "push").returncode != 0:
        return 1
    if run_git(repo_root, "push", "origin", tag_name).returncode != 0:
        return 1

    print("push 完了！GitHub Actions でビルドと PyPI 公開が開始されます。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())