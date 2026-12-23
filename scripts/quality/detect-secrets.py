#!/usr/bin/env python3
"""Read-only secret detector over git-tracked files (IMP-064).

Usage: detect-secrets.py [--root DIR] [PATH ...]
Prints JSON; a finding carries only path, line, rule id and "REDACTED", never any
part of the value. Exit 0 clean, 1 findings, 2 error.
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

TOOL = "detect-secrets"
MAX_BYTES = 1024 * 1024
LIMITS = [
    "Scans the working tree of tracked files only; git history is not scanned.",
    "Patterns are few and non-exhaustive; other secret formats are not detected.",
    "No findings does not mean there are no secrets.",
    "Secret values that are unquoted, shorter than 12 characters, letter-or-digit-less or slash-containing "
    "are not detected; read skipped, because an incomplete scan still exits 0 or 1 by findings.",
]
RULES = {
    "private-key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "aws-access-key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "github-token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{36}\b"),
    "google-api-key": re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    "generic-secret-assignment": re.compile(
        # Quoted literal of 12+ characters with a letter and a digit; `$`, braces, parentheses and
        # slashes are left out so shell references, templates and paths are not secrets.
        # `\w{0,40}` is bounded so a long run of word characters cannot cause quadratic backtracking.
        r"(?i)(?:password|passwd|secret|token|api[_-]?key)\w{0,40}[\"']?\s*[:=]\s*"
        r"[\"'](?=[^\"'\s]*\d)(?=[^\"'\s]*[a-z])[^\"'\s${}()/]{12,}[\"']"
    ),
}


class ToolError(Exception):
    pass


def tracked_files(root: str) -> list[str]:
    try:
        out = subprocess.run(
            ["git", "-C", root, "ls-files", "-z"], capture_output=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        raise ToolError("root is not a readable git repository") from None
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def scan_file(root: str, real_root: str, rel: str, findings: list, skipped: list) -> None:
    full = os.path.join(root, rel)
    try:
        info = os.lstat(full)
        # A symlinked file, or a tracked path under a directory swapped for a symlink, is never read.
        if stat.S_ISLNK(info.st_mode) or not os.path.realpath(full).startswith(real_root + os.sep):
            return skipped.append({"path": rel, "reason": "symlink"})
        if not stat.S_ISREG(info.st_mode):
            return skipped.append({"path": rel, "reason": "unreadable"})
        if info.st_size > MAX_BYTES:
            return skipped.append({"path": rel, "reason": "oversized"})
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        with os.fdopen(os.open(full, flags), "rb") as fh:
            data = fh.read(MAX_BYTES + 1)
    except OSError:
        return skipped.append({"path": rel, "reason": "unreadable"})
    if len(data) > MAX_BYTES:
        return skipped.append({"path": rel, "reason": "oversized"})
    if b"\0" in data:
        return skipped.append({"path": rel, "reason": "binary"})
    for number, line in enumerate(data.decode("utf-8", "replace").splitlines(), 1):
        for rule, pattern in RULES.items():
            if pattern.search(line):
                findings.append({"path": rel, "line": number, "rule": rule, "value": "REDACTED"})


def run(root: str, paths: list[str]) -> tuple[list, list]:
    tracked = tracked_files(root)
    if paths:
        wanted = [posixpath.normpath(p.replace(os.sep, "/")) for p in paths]
        known = set(tracked)
        if any(p not in known for p in wanted):
            raise ToolError("an explicit path is not a git-tracked file")
        tracked = wanted
    findings: list = []
    skipped: list = []
    real_root = os.path.realpath(root)
    for rel in tracked:
        scan_file(root, real_root, rel, findings, skipped)
    return findings, skipped


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", default=".")
    parser.add_argument("paths", nargs="*", metavar="PATH")
    args = parser.parse_args()
    try:
        findings, skipped = run(args.root, args.paths)
    except ToolError as exc:
        print(json.dumps({"tool": TOOL, "error": str(exc)}))
        return 2
    except Exception:  # noqa: BLE001 - any other failure maps to a constant message, never content
        print(json.dumps({"tool": TOOL, "error": "unexpected failure while scanning"}))
        return 2
    print(json.dumps(
        {"tool": TOOL, "findings": findings, "skipped": skipped, "incomplete": bool(skipped), "limits": LIMITS},
        indent=2,
    ))
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
