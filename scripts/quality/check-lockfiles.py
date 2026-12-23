#!/usr/bin/env python3
"""Read-only lockfile and install-script checker over git-tracked files (IMP-064).

Usage: check-lockfiles.py [--root DIR]
Prints JSON findings {path, rule, detail}. Exit 0 clean, 1 findings, 2 error.
Needs Python 3.11+ (tomllib).
"""

from __future__ import annotations

import argparse
import json
import os
import posixpath
import re
import stat
import subprocess
import sys
import tomllib

TOOL = "check-lockfiles"
MAX_BYTES = 5 * 1024 * 1024
LIFECYCLE = ("preinstall", "install", "postinstall", "prepare")
LIMITS = [
    "Tracked pyproject.toml, uv.lock, package.json and package-lock.json only.",
    "package-lock lockfileVersion 1 (dependencies key) and requirements files are not checked; missing-lock "
    "fires when the lock is not tracked in git (for example an ignored uv.lock); read skipped (incomplete).",
    "Only [project].dependencies is compared with uv.lock; extras, groups and versions are not.",
    "Lock content is not audited for known vulnerabilities; no network is used.",
]


class ToolError(Exception):
    pass


def norm(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()  # PEP 503


def load(root, rel, parse, skipped):
    """Parsed file, or None when it was skipped (symlink, oversized, unreadable)."""
    full = os.path.join(root, rel)
    try:
        info = os.lstat(full)
        # A symlinked file, or a tracked path under a directory swapped for a symlink, is never read.
        if stat.S_ISLNK(info.st_mode) or not os.path.realpath(full).startswith(os.path.realpath(root) + os.sep):
            return skipped.append({"path": rel, "reason": "symlink"})
        if not stat.S_ISREG(info.st_mode):
            return skipped.append({"path": rel, "reason": "unreadable"})
        if info.st_size > MAX_BYTES:
            return skipped.append({"path": rel, "reason": "oversized"})
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(full, flags), "rb") as fh:
            raw = fh.read(MAX_BYTES + 1)
    except OSError:
        return skipped.append({"path": rel, "reason": "unreadable"})
    if len(raw) > MAX_BYTES:
        return skipped.append({"path": rel, "reason": "oversized"})
    try:
        return parse(raw.decode("utf-8"))
    except ValueError:  # TOMLDecodeError, JSONDecodeError and UnicodeDecodeError are ValueErrors
        raise ToolError("cannot parse a manifest or lock file") from None


def check_python(root, rel, lock_rel, tracked, out, skipped):
    data = load(root, rel, tomllib.loads, skipped)
    lock = load(root, lock_rel, tomllib.loads, skipped) if lock_rel in tracked else None  # load both: report every skip
    if data is None:
        return
    if lock_rel not in tracked:
        return out.append((rel, "missing-lock", "uv.lock is not tracked next to the manifest"))
    if lock is None:
        return
    locked = {norm(p.get("name", "")) for p in lock.get("package", [])}
    for dep in data.get("project", {}).get("dependencies", []):
        m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", dep)
        if m and norm(m.group(1)) not in locked:
            out.append((rel, "dependency-not-in-lock", f"{m.group(1)} is not in uv.lock"))


def check_node(root, rel, lock_rel, tracked, out, skipped):
    data = load(root, rel, json.loads, skipped)
    lock = load(root, lock_rel, json.loads, skipped) if lock_rel in tracked else None  # load both: report every skip
    if data is None:
        return
    scripts = data.get("scripts") or {}
    for name in LIFECYCLE:
        if name in scripts.keys():  # a wrong shape raises and maps to the constant error
            out.append((rel, "lifecycle-script", f"root script {name} is defined"))
    if lock_rel not in tracked:
        return out.append((rel, "missing-lock", "package-lock.json is not tracked next to the manifest"))
    if lock is None:
        return
    for key, entry in (lock.get("packages") or {}).items():
        if key and entry.get("hasInstallScript") is True:
            out.append((lock_rel, "install-script", f"{key.rsplit('node_modules/', 1)[-1]} has an install script"))


def check_all(root: str):
    out: list = []
    skipped: list = []
    try:
        raw = subprocess.run(["git", "-C", root, "ls-files", "-z"], capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        raise ToolError("root is not a readable git repository") from None
    tracked = {p for p in raw.decode("utf-8", "surrogateescape").split("\0") if p}
    for rel in sorted(tracked):
        folder, base = posixpath.split(rel)
        if base == "pyproject.toml":
            check_python(root, rel, posixpath.join(folder, "uv.lock"), tracked, out, skipped)
        elif base == "package.json":
            check_node(root, rel, posixpath.join(folder, "package-lock.json"), tracked, out, skipped)
    return out, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".")
    args = parser.parse_args()
    try:
        out, skipped = check_all(args.root)
    except ToolError as exc:
        print(json.dumps({"tool": TOOL, "error": str(exc)}))
        return 2
    except Exception:  # noqa: BLE001 - any other failure maps to a constant message, never content
        print(json.dumps({"tool": TOOL, "error": "unexpected failure while checking"}))
        return 2
    findings = [{"path": p, "rule": r, "detail": d} for p, r, d in out]
    print(json.dumps(
        {"tool": TOOL, "findings": findings, "skipped": skipped, "incomplete": bool(skipped), "limits": LIMITS},
        indent=2,
    ))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
