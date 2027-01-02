#!/usr/bin/env python3
"""Bump version in all locations, commit, and create a git tag.

Usage:
    python scripts/bump_version.py patch              # 1.2.3 -> 1.2.4
    python scripts/bump_version.py minor              # 1.2.3 -> 1.3.0
    python scripts/bump_version.py major              # 1.2.3 -> 2.0.0
    python scripts/bump_version.py 1.2.3              # explicit version
    python scripts/bump_version.py patch --dry-run    # preview changes
"""
import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Optional

# ── Per-repo config: one entry per file ──────────────────────────────────
# A "json" entry can name several places in its file. A copy of this script
# from another repo may lack that, so do not replace the code below with it.
VERSION_FILES = [
    ("package.json", "json", "version"),
    # The lock file states the version twice: at the top and in the root package.
    ("package-lock.json", "json", "version", ("packages", "", "version")),
]
# ─────────────────────────────────────────────────────────────────────────

SEMVER_RE = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")


def parse_version(version: str) -> tuple[int, int, int]:
    m = SEMVER_RE.match(version)
    if not m:
        print(f"ERROR: invalid semver: {version!r}")
        sys.exit(1)
    return int(m.group(1)), int(m.group(2)), int(m.group(3))


def bump_component(version: str, component: str) -> str:
    major, minor, patch = parse_version(version)
    if component == "major":
        return f"{major + 1}.0.0"
    elif component == "minor":
        return f"{major}.{minor + 1}.0"
    elif component == "patch":
        return f"{major}.{minor}.{patch + 1}"
    raise ValueError(f"unknown component: {component}")


def read_current_version() -> str:
    filepath, handler_type, *args = VERSION_FILES[0]
    path = Path(filepath)
    if not path.exists():
        print(f"ERROR: {filepath} not found")
        sys.exit(1)
    text = path.read_text()
    if handler_type == "regex":
        pattern = args[0]
        m = re.search(pattern, text, re.MULTILINE)
        if not m:
            print(f"ERROR: version pattern not found in {filepath}")
            sys.exit(1)
        version_match = re.search(r'"([^"]+)"', m.group(0))
        if not version_match:
            print(f"ERROR: could not extract version string from {filepath}")
            sys.exit(1)
        return version_match.group(1)
    elif handler_type == "json":
        key = args[0]
        data = json.loads(text)
        return data[key]
    raise ValueError(f"unknown handler: {handler_type}")


def resolve_version(arg: str) -> str:
    if arg in ("major", "minor", "patch"):
        current = read_current_version()
        new = bump_component(current, arg)
        print(f"Current version: {current}")
        print(f"Bump {arg}: {current} -> {new}")
        return new
    parse_version(arg)  # validate
    return arg


def prepare_update(
    filepath: str,
    handler_type: str,
    args: list,
    new_version: str,
) -> Optional[tuple[str, str]]:
    """Check one file and work out its new text, without writing it.

    Returns the new text and a description of the change, or None if the
    pattern of a "regex" entry matches nothing. Exits if the file or a place
    named in a "json" entry is missing.
    """
    path = Path(filepath)
    if not path.exists():
        print(f"ERROR: {filepath} not found")
        sys.exit(1)

    if handler_type == "regex":
        pattern, template = args[0], args[1]
        text = path.read_text()
        replacement = template.format(version=new_version)
        updated, count = re.subn(
            pattern, replacement, text, count=1, flags=re.MULTILINE
        )
        if count == 0:
            print(f"  WARNING: no match in {filepath}")
            return None
        return updated, filepath

    elif handler_type == "json":
        # Each argument names one place: a key, or a tuple of nested keys.
        data = json.loads(path.read_text())
        old_versions = []
        for location in args:
            *parents, key = (location,) if isinstance(location, str) else location
            holder = data
            try:
                for parent in parents:
                    holder = holder[parent]
                old_versions.append(holder[key])
            except KeyError as missing:
                print(f"ERROR: {filepath} has no {missing} entry")
                sys.exit(1)
            holder[key] = new_version
        old = ", ".join(dict.fromkeys(old_versions))
        return (
            json.dumps(data, indent=2) + "\n",
            f"{filepath}: {old} -> {new_version}",
        )

    raise ValueError(f"unknown handler: {handler_type}")


def bump(
    new_version: str, dry_run: bool, no_commit: bool, no_tag: bool
) -> None:
    print(f"\nBumping to {new_version}:")
    # Check every file before writing the first one, so that a missing file, or
    # one without its version entry, leaves the others unchanged.
    updates = []
    for filepath, handler_type, *args in VERSION_FILES:
        update = prepare_update(filepath, handler_type, args, new_version)
        if update is not None:
            updates.append((filepath, *update))

    files_changed = []
    for filepath, text, description in updates:
        if dry_run:
            print(f"  Would update {description}")
        else:
            Path(filepath).write_text(text)
            print(f"  Updated {description}")
        files_changed.append(filepath)

    if dry_run:
        print("\nDry run complete. No files modified.")
        return

    if not files_changed:
        print("\nNo files were updated.")
        return

    if not no_commit:
        subprocess.run(["git", "add"] + files_changed, check=True)
        subprocess.run(
            ["git", "commit", "-m", f"chore: bump version to {new_version}"],
            check=True,
        )

    tag = f"v{new_version}"
    if not no_tag and not no_commit:
        subprocess.run(["git", "tag", tag], check=True)
        print(f"\nCreated tag {tag}. Run:\n  git push && git push origin {tag}")
    elif not no_commit:
        print(f"\nCommitted. Tag skipped (--no-tag).")
    else:
        print(f"\nFiles updated. Commit and tag skipped.")


def main() -> None:
    parser = argparse.ArgumentParser(description="Bump project version")
    parser.add_argument(
        "version",
        help="New version (X.Y.Z) or increment (major, minor, patch)",
    )
    parser.add_argument(
        "--dry-run", action="store_true", help="Preview changes only"
    )
    parser.add_argument(
        "--no-tag", action="store_true", help="Skip git tag creation"
    )
    parser.add_argument(
        "--no-commit", action="store_true", help="Skip git commit"
    )
    args = parser.parse_args()

    new_version = resolve_version(args.version)
    bump(new_version, args.dry_run, args.no_commit, args.no_tag)


if __name__ == "__main__":
    main()
