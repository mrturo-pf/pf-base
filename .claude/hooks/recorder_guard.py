#!/usr/bin/env python3
"""PreToolUse hook for pf-agt-recorder: the one agent that records the owner's approvals and gate verdicts.

It allows `Edit` only (no `Write`, no Bash), only on a Markdown file under `improvements/records/`, and only
when the edit adds, removes or changes lines of the record-metadata shape and nothing else:

  Approved: <text> | Product-review: <text> | Tech-review: <text> | Superseded-by: <text>
  (optionally bold: `**Approved:** ...`), one whole line of at most 300 characters (prefix included), no `@`, no format characters (category Cf: zero-width, bidi), no `<` (HTML or a `<!--` that would hide the rest of the
  record when rendered), no `](` (link), no backtick fence; at most 4 lines changed per edit; absolute `file_path` only.

Every allowed edit is an "ask": the owner confirms the exact lines, which is the authorization. In any mode
other than `default` it denies (an auto-mode prompt is not guaranteed to reach the owner), like the operator.
A guard against accidents and prompt injection, not a sandbox: same OS user as the owner.
"""
from __future__ import annotations

import difflib
import json
import os
import re
import sys
import unicodedata

RECORDS = "improvements/records/"
# No control or Unicode line separators inside a line (\r, \x85, \u2028, \u2029 ...): they would hide a second line.
LINE = re.compile(r"(?:\*\*)?(?:Approved|Product-review|Tech-review|Superseded-by):(?:\*\*)? [^\s\x00-\x1f\x7f-\x9f\u2028\u2029][^\x00-\x1f\x7f-\x9f\u2028\u2029]*")
# A removed line may also be a bare, empty `Approved:` placeholder; an added line never may.
EMPTY = re.compile(r"(?:\*\*)?(?:Approved|Product-review|Tech-review|Superseded-by):(?:\*\*)?")
MAX_LINE = 300  # the whole line, bold markers included
MAX_CHANGED = 4  # lines changed (added or removed) per edit
MAX_INPUT = 20_000  # old_string / new_string characters, checked before the diff
MAX_FILE = 1_000_000  # bytes of the record, checked before it is read and diffed
FORBIDDEN = ("@", "```", "<", "](")


def block(message: str) -> int:
    print(f"recorder_guard: {message}", file=sys.stderr)
    return 2


def changed_lines(old: str, new: str) -> list[tuple[str, bool]]:
    """Every line that differs between old and new as (line, added), whole lines only."""
    old_lines, new_lines = old.split("\n"), new.split("\n")  # only \n splits: the file is compared as a whole
    out: list[tuple[str, bool]] = []
    for tag, a0, a1, b0, b1 in difflib.SequenceMatcher(None, old_lines, new_lines, autojunk=False).get_opcodes():
        if tag != "equal":
            out += [(x, False) for x in old_lines[a0:a1]] + [(x, True) for x in new_lines[b0:b1]]
    return out


def evaluate(tool: str, tool_input: dict, root: str, permission_mode: object) -> tuple[str, str]:
    """("deny", reason) or ("ask", prompt)."""
    if tool != "Edit":
        return "deny", "pf-agt-recorder edits with Edit only; Write is not allowed"
    if not root:
        return "deny", "CLAUDE_PROJECT_DIR is not set; blocking"
    path = tool_input.get("file_path")
    old, new = tool_input.get("old_string"), tool_input.get("new_string")
    if not isinstance(path, str) or not path or not isinstance(old, str) or not isinstance(new, str):
        return "deny", "unexpected Edit input"
    if tool_input.get("replace_all"):
        return "deny", "replace_all is not allowed"
    if not os.path.isabs(path):
        return "deny", f"file_path must be absolute; blocked: {path[:80]}"
    if len(old) > MAX_INPUT or len(new) > MAX_INPUT:
        return "deny", f"old_string and new_string are limited to {MAX_INPUT} characters"
    full = path
    relative = os.path.relpath(os.path.realpath(full), os.path.realpath(root)).replace("\\", "/")
    if not (relative.startswith(RECORDS) and relative.endswith(".md")) or ".." in relative.split("/"):
        return "deny", f"pf-agt-recorder may edit only Markdown files under {RECORDS}; blocked: {path}"
    if not old:
        return "deny", "an empty old_string is not allowed"
    try:
        if os.path.getsize(os.path.realpath(full)) > MAX_FILE:
            return "deny", f"{path} is larger than {MAX_FILE} bytes; the owner edits it"
        with open(os.path.realpath(full), encoding="utf-8", newline="") as handle:
            text = handle.read()
    except (OSError, UnicodeDecodeError):
        return "deny", f"cannot read {path}; the recorder edits existing records only"
    if text.count(old) != 1:
        return "deny", "old_string must occur exactly once in the file"
    # Diff only the whole lines the edit touches (a diff of a huge file of identical lines would be quadratic); the rest is equal.
    start = text.find(old)
    first = text.rfind("\n", 0, start) + 1
    stop = text.find("\n", start + len(old))
    stop = len(text) if stop < 0 else stop
    lines = changed_lines(text[first:stop], text[first:start] + new + text[start + len(old):stop])
    if not lines:
        return "deny", "the edit changes nothing"
    if len(lines) > MAX_CHANGED:
        return "deny", f"at most {MAX_CHANGED} lines may change per edit; this one changes {len(lines)}"
    for line, added in lines:
        body = line[:-1] if line.endswith("\r") else line
        if not (LINE.fullmatch(body) and re.search(r"[A-Za-z0-9]", body.split(":", 1)[1]) or (not added and EMPTY.fullmatch(body))) or len(body) > MAX_LINE or any(token in line for token in FORBIDDEN) or any(unicodedata.category(char) == "Cf" for char in line):
            return "deny", f"only Approved:, Product-review:, Tech-review: and Superseded-by: lines (one line, <= {MAX_LINE} chars, none of @ < ]( or a backtick fence) may change; refused: {line[:80]!r}"
    if permission_mode != "default":
        return "deny", "the recorder works only in a normal (default) permission mode session; the owner confirms each record"
    shown = "; ".join(repr(line) for line, _ in lines)
    return "ask", f"pf-agt-recorder wants to record in {relative}: {shown}. Confirm only if you commanded this record."


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return block("unreadable hook input; blocking")
    if not isinstance(payload, dict) or not isinstance(payload.get("tool_input"), dict):
        return block("unexpected hook input; blocking")
    verdict, reason = evaluate(
        str(payload.get("tool_name", "")), payload["tool_input"], os.environ.get("CLAUDE_PROJECT_DIR", ""), payload.get("permission_mode")
    )
    if verdict == "deny":
        return block(reason)
    print(json.dumps({"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": reason}}))
    return 0


def guarded_main() -> int:
    """Run `main`, turning any uncaught error into a block (exit 1 would not block)."""
    try:
        return main()
    except Exception as error:  # fail closed
        return block(f"internal error, blocking: {type(error).__name__}")


if __name__ == "__main__":
    sys.exit(guarded_main())
