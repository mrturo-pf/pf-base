#!/usr/bin/env python3
"""PreToolUse hook for pf-agt-tester: allow Edit/Write only on test files.

Reads the tool call JSON from stdin. Exits 2 (block) unless the target, after
resolving symlinks, is inside an allowed test directory of this workspace
(`CLAUDE_PROJECT_DIR`). Without `CLAUDE_PROJECT_DIR` it blocks everything.
"""
import json
import os
import re
import sys

# Matched against the path relative to the workspace root, after resolving symlinks.
ALLOWED = (
    re.compile(r"modules/[^/]+/tests/.+"),
    re.compile(r"modules/pf-svc-common/scripts/tests/.+"),
    # pf-base evidence-script tests (IMP-064); the scripts themselves stay outside the tester scope.
    re.compile(r"scripts/quality/tests/.+"),
    # pytest conftest next to pyproject.toml (modules/pf-svc-reference/conftest.py).
    re.compile(r"modules/[^/]+/conftest\.py"),
)


# Test directories of repositories that live next to the workspace (siblings of
# `CLAUDE_PROJECT_DIR`), outside `modules/`. Only `.py` files below the directory are
# allowed, and the path is matched after resolving symlinks.
EXTERNAL_TEST_DIRS = ("gcp-scheduler-runner/test",)


def block(message: str) -> int:
    print(f"tests_only: {message}", file=sys.stderr)
    return 2


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return block("unreadable hook input; blocking.")
    root = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if not root:
        return block("CLAUDE_PROJECT_DIR is not set; blocking.")
    path = (payload.get("tool_input") or {}).get("file_path", "")
    if not isinstance(path, str) or not path:
        return block("no file_path in the tool input; blocking.")
    if not os.path.isabs(path):
        path = os.path.join(root, path)
    # realpath resolves every existing component, so a symlink inside tests/ that
    # points at production code resolves to its real target and is blocked.
    real = os.path.realpath(path)
    real_root = os.path.realpath(root)
    relative = os.path.relpath(real, real_root).replace("\\", "/")
    for external in EXTERNAL_TEST_DIRS:
        base = os.path.realpath(os.path.join(real_root, "..", external))
        if real.startswith(base + os.sep) and real.endswith(".py"):
            return 0
    if relative == ".." or relative.startswith("../") or os.path.isabs(relative):
        return block(f"path is outside the workspace: {path}")
    if any(pattern.fullmatch(relative) for pattern in ALLOWED):
        return 0
    return block(f"pf-agt-tester may only edit test files (modules/*/tests/); blocked: {path}")


def guarded_main() -> int:
    """Run `main`, turning any uncaught error into a block (exit 1 would not block)."""
    try:
        return main()
    except Exception as error:  # fail closed
        return block(f"internal error, blocking: {type(error).__name__}")


if __name__ == "__main__":
    sys.exit(guarded_main())
