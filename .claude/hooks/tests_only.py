#!/usr/bin/env python3
"""PreToolUse hook for pf-tester: allow Edit/Write only on test files.

Reads the tool call JSON from stdin. Exits 2 (block) when the target path is not
inside an allowed test directory of the PF workspace.
"""
import json
import re
import sys

ALLOWED = (
    re.compile(r"/modules/[^/]+/tests/"),
    re.compile(r"/modules/pf-svc-common/scripts/tests/"),
)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        print("tests_only: unreadable hook input; blocking.", file=sys.stderr)
        return 2
    path = (payload.get("tool_input") or {}).get("file_path", "")
    normalized = path.replace("\\", "/")
    if ".." in normalized.split("/"):
        print(f"tests_only: path traversal is not allowed: {path}", file=sys.stderr)
        return 2
    if any(pattern.search(normalized) for pattern in ALLOWED):
        return 0
    print(
        f"pf-tester may only edit test files (modules/*/tests/); blocked: {path}",
        file=sys.stderr,
    )
    return 2


if __name__ == "__main__":
    sys.exit(main())
