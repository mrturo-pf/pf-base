#!/usr/bin/env python3
"""PreToolUse hook for read-only PF agents: allow only read-only Bash commands.

Reads the tool call JSON from stdin. Exits 2 (block) unless every command in the
line is on the read-only allowlist. Pipes and `&&`/`||`/`;` chains are allowed when
every segment is allowed. Redirections, command substitution, and unknown commands
are blocked.
"""
import json
import re
import shlex
import sys

READ_ONLY = {
    "ls", "cat", "head", "tail", "wc", "grep", "rg", "sort", "uniq", "cut", "tr",
    "pwd", "stat", "file", "diff", "basename", "dirname", "realpath", "find", "git",
}
GIT_READ_ONLY = {
    "log", "status", "diff", "show", "rev-parse", "ls-files", "blame", "shortlog",
    "cat-file", "ls-tree", "describe", "merge-base",
}
FIND_BLOCKED = {"-exec", "-execdir", "-ok", "-okdir", "-delete", "-fprint", "-fprintf", "-fls"}
SEPARATORS = re.compile(r"\|\||&&|;|\||\n")


def block(reason: str) -> int:
    print(f"read-only agent: {reason}", file=sys.stderr)
    return 2


def check_segment(segment: str) -> str | None:
    try:
        words = shlex.split(segment)
    except ValueError:
        return f"unparseable command: {segment!r}"
    if not words:
        return None
    command = words[0]
    if command not in READ_ONLY:
        return f"command not allowed: {command}"
    if command == "git":
        subcommand = next((w for w in words[1:] if not w.startswith("-")), "")
        if subcommand not in GIT_READ_ONLY:
            return f"git subcommand not allowed: {subcommand or '(none)'}"
    if command == "find" and FIND_BLOCKED.intersection(words):
        return "find with an action flag is not allowed"
    if command in {"tail"} and any(w in {"-f", "-F", "--follow"} for w in words):
        return "tail --follow is not allowed"
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return block("unreadable hook input; blocking")
    command = (payload.get("tool_input") or {}).get("command", "")
    if ">" in command or "`" in command or "$(" in command or "<(" in command:
        return block("redirection and command substitution are not allowed")
    for segment in SEPARATORS.split(command):
        problem = check_segment(segment.strip())
        if problem:
            return block(problem)
    return 0


if __name__ == "__main__":
    sys.exit(main())
