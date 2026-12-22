#!/usr/bin/env python3
"""PreToolUse hook for pf-agt-tester (matcher `Bash`).

Reads the tool call JSON from stdin and exits 2 (block) unless every command in the
line is either read-only (the exact rules of `readonly_bash.py`, imported, not copied)
or one of the test and lint commands documented in the repositories' `AGENTS.md`:

  - `uv run pytest ...` and `uv run ruff check ...` (no `--fix`)
  - `make test|test-cov|dead-code|typecheck|duplicate-code*`
  - `npx jest ...`, `npx eslint ...` (no `--fix`), `npm test`, `npm run lint|test|
    test:coverage|check`
  - `python3 -m unittest discover -s scripts/tests`, `python3 scripts/check_docs.py`,
    `python3 -m py_compile ...`, `bash -n ...`, `jq empty <file>`

`make lint` and `make check` are deliberately NOT allowed: in the Python services
they run `ruff check --fix` and `ruff format` over `src/`, which would rewrite
production code from an agent that may only edit tests.

Commands are joined with `|`, `&&`, `||`, `;`. Redirections other than `2>/dev/null`
and `2>&1`, `&`, subshells, command substitution, and multi-line input are blocked,
so are `sed -i`, `tee`, `cp`, `mv`, `git checkout|restore|stash`, and anything else
not listed above. An environment prefix is accepted only as `PF_*=value` and a
`*_DATABASE_URL` must point at a loopback host.

KNOWN LIMITATION: a test that runs is arbitrary code. It can modify any file the
operating system lets the process write, and no PreToolUse hook can prevent that.
That gap is closed by the post-run scope check (see
docs/agents/scope-check-proposal.md), not by this hook.

SIBLING RUNNER: the owner also allows `pf-agt-tester` to run the sibling `gcp-scheduler-runner`
repository's tests (`<workspace>/../gcp-scheduler-runner/.venv/bin/python -m pytest`,
`black --check`, `isort --check-only`) when every path argument is below its `test/`
directory and at least one is given; it takes no environment prefix and no `cd`. The
matching write exception is in `tests_only.py`. This is the only place outside the
workspace where any PF agent may write or run tests (reads are not path-limited).
"""
from __future__ import annotations

import json
import os
import re
import sys

sys.path.append(os.path.dirname(os.path.realpath(__file__)))  # after the standard library

try:  # an import error exits 1, which does not block: fail closed instead
  from hook_shell import (  # noqa: E402
    ENV_ASSIGNMENT,
    basename,
    database_url_problem,
    path_problem,
    split_segments,
    suspicious_command_word,
  )
  from readonly_bash import check_command as check_read_only  # noqa: E402
except Exception as import_error:
    print(f"tester_bash: cannot load helpers ({type(import_error).__name__}); blocking", file=sys.stderr)
    sys.exit(2)

PF_ENV = re.compile(r"^PF_[A-Z0-9_]*=")
ANY_DATABASE_URL = re.compile(r"[A-Z0-9_]*DATABASE_URL=")
PROTECTED = (".claude", "improvements/records")
MAKE_ALLOWED = {
    "test", "test-cov", "dead-code", "typecheck", "duplicate-code",
    "duplicate-code-tests", "duplicate-code-src",
}
PYTEST_BLOCKED = {
    "-p", "-c", "-o", "--override-ini", "--junitxml", "--junit-xml", "--basetemp",
    "--log-file", "--resultlog", "--result-log", "--confcutdir", "--rootdir",
}
RUFF_BLOCKED_PREFIXES = ("--fix", "--unsafe-fixes", "--output-file", "--add-noqa", "--config", "--watch")
JEST_BLOCKED_PREFIXES = (
    "--config", "-c", "--outputFile", "--reporters", "--globalSetup", "--globalTeardown",
    "--setupFiles", "--testRunner", "--transform", "--json",
)
ESLINT_BLOCKED_PREFIXES = (
    "--fix", "--output-file", "-o", "--config", "-c", "--rulesdir", "--plugin",
    "--resolve-plugins-relative-to",
)
NPM_RUN_ALLOWED = {"lint", "test", "test:coverage", "check"}
UNITTEST_PATTERN = ["-m", "unittest", "discover", "-s", "scripts/tests"]


RUNNER_SIBLING = "gcp-scheduler-runner"
RUNNER_PYTEST_FLAGS = {"-q", "-v", "-x", "-s", "-vv", "--no-header", "-rA", "-ra"}
RUNNER_VALUE_FLAG = re.compile(r"^[A-Za-z0-9_ ()]+$")


def runner_command(words: list[str]) -> bool:
    """True for a test or style check of the sibling runner repo's `test/` directory.

    Only absolute paths are accepted: `<workspace>/../gcp-scheduler-runner/.venv/bin/`
    `python -m pytest`, `black --check` or `isort --check-only`, and every file or
    directory argument must resolve to a `.py` file or directory below the runner's
    `test/` directory. No other option and no `cd` or environment prefix is accepted.
    """
    root = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if not root or not os.path.isabs(words[0]):
        return False
    runner = os.path.normpath(os.path.join(os.path.realpath(root), "..", RUNNER_SIBLING))
    if os.path.dirname(os.path.normpath(words[0])) != os.path.join(runner, ".venv", "bin"):
        return False
    tests_root = os.path.realpath(os.path.join(runner, "test"))

    def inside_tests(arg: str) -> bool:
        real = os.path.realpath(arg)
        return os.path.isabs(arg) and (real == tests_root or real.startswith(tests_root + os.sep))

    tool, args = os.path.basename(words[0]), words[1:]
    if tool == "python":
        if args[:2] != ["-m", "pytest"]:
            return False
        args, flags_ok = args[2:], RUNNER_PYTEST_FLAGS
    elif tool == "black":
        if "--check" not in args:
            return False
        flags_ok = {"--check", "--line-length=100"}
    elif tool == "isort":
        if "--check-only" not in args:
            return False
        flags_ok = {"--check-only"}
    else:
        return False
    index = 0
    paths = 0
    while index < len(args):
        word = args[index]
        if word == "-k" and tool == "python":
            if index + 1 >= len(args) or not RUNNER_VALUE_FLAG.match(args[index + 1]):
                return False
            index += 2
            continue
        if word.startswith("-"):
            if word not in flags_ok and not (tool == "python" and word.startswith("--tb=")):
                return False
        elif not inside_tests(word):
            return False
        else:
            paths += 1
        index += 1
    return paths > 0


def option_blocked(args: list[str], blocked: set[str] | tuple[str, ...]) -> bool:
    for word in args:
        name = word.split("=", 1)[0]
        if isinstance(blocked, tuple):
            if any(word.startswith(prefix) for prefix in blocked):
                return True
        elif name in blocked or (
            # argparse accepts unambiguous abbreviations: --junit -> --junitxml
            name.startswith("--") and len(name) > 2 and any(b.startswith(name) for b in blocked if b.startswith("--"))
        ) or (
            # attached short forms: -pplugin, -oaddopts=x, -cfile.ini
            len(word) > 2 and word[:2] in blocked and not word.startswith("--")
        ):
            return True
    return False


def workspace_dir_problem(path: str) -> str | None:
    return path_problem(path, os.environ.get("CLAUDE_PROJECT_DIR", ""), None, PROTECTED)


def strip_directory_option(words: list[str]) -> tuple[list[str], str | None]:
    """Remove `git -C P`, `make -C P`, `uv run --directory P` after checking P.

    A subagent's shell starts at the workspace root on every call, so the tests of a
    module can only run through these forms or through `cd P && ...`.
    """
    command, args = basename(words[0]), words[1:]
    option = {"git": "-C", "make": "-C"}.get(command)
    if command == "uv" and args[:1] == ["run"]:
        option, head, args = "--directory", words[:2], args[1:]
    else:
        head = words[:1]
    if option and option in args:
        index = args.index(option)
        if index + 1 >= len(args):
            return words, f"{option} without a path"
        problem = workspace_dir_problem(args[index + 1])
        if problem:
            return words, problem
        args = args[:index] + args[index + 2:]
        if option in args:  # a second -C is cumulative and would escape the checked path
            return words, f"{option} may be given only once"
    return head + args, None


def documented_command(words: list[str], allow_runner: bool = True) -> bool:
    """True when `words` (env prefix removed) is a documented test or lint command."""
    if allow_runner and runner_command(words):
        return True
    if "/" in words[0]:  # a path could name a script planted under tests/, not the real tool
        return False
    command, args = words[0], words[1:]
    if command == "uv" and args[:1] == ["run"]:
        tool = args[1:2]
        rest = args[2:]
        if tool == ["pytest"]:
            cov_with_path = any(
                w.startswith("--cov-report") and (":" in w or (w == "--cov-report" and ":" in nxt))
                for w, nxt in zip(rest, rest[1:] + [""])
            )
            return not option_blocked(rest, PYTEST_BLOCKED) and not cov_with_path
        if tool == ["ruff"] and rest[:1] == ["check"]:
            return not option_blocked(rest[1:], RUFF_BLOCKED_PREFIXES)
        return False
    if command == "make":
        # Only -j/-k/-s and PF_* variables: make exports command-line variables to its
        # recipes (PYTEST_ADDOPTS, PYTHONPATH) and -C/-f/--eval change what it runs.
        if any(a.startswith("-") and not a.startswith(("-j", "-k", "-s")) for a in args):
            return False
        if any("=" in a and not PF_ENV.match(a) for a in args):
            return False
        targets = [a for a in args if not a.startswith("-") and "=" not in a]
        return bool(targets) and all(t in MAKE_ALLOWED for t in targets)
    if command == "npx" and args[:1] == ["jest"]:
        return not option_blocked(args[1:], JEST_BLOCKED_PREFIXES)
    if command == "npx" and args[:1] == ["eslint"]:
        return not option_blocked(args[1:], ESLINT_BLOCKED_PREFIXES)
    if command == "npm":
        if args == ["test"]:
            return True
        return args[:1] == ["run"] and len(args) == 2 and args[1] in NPM_RUN_ALLOWED
    if command.startswith("python"):
        if args[:5] == UNITTEST_PATTERN and len(args) == 5:
            return True
        if args[:2] == ["-m", "py_compile"]:
            return len(args) > 2 and not any(a.startswith("-") for a in args[2:])
        if args[:1] == ["scripts/check_docs.py"]:
            return not any(a in {"--fix", "--write"} for a in args[1:])
        return False
    if command == "bash":
        return args[:1] == ["-n"] and len(args) > 1
    if command == "jq":
        return args[:1] == ["empty"] and len(args) == 2
    return False


def check(command: str) -> str | None:
    segments, problem = split_segments(command, allow_redirects=False)
    if problem:
        return problem
    if not segments:
        return None
    for segment in segments:
        words = segment.words
        if words[0] == "cd":
            if len(words) != 2:
                return "cd takes exactly one path"
            problem = workspace_dir_problem(words[1])
            if problem:
                return f"cd target not allowed: {problem}"
            continue
        if suspicious_command_word(words[0]):
            return f"command name built by the shell is not allowed: {words[0]}"
        words, problem = strip_directory_option(words)
        if problem:
            return problem
        prefix_length = next(
            (i for i, w in enumerate(words) if not ENV_ASSIGNMENT.match(w)), len(words)
        )
        env, rest = words[:prefix_length], words[prefix_length:]
        if any(ANY_DATABASE_URL.search(w) for w in rest):
            return "database URL assignment is only allowed as a leading PF_*_DATABASE_URL prefix"
        if not rest:
            return "environment assignment without a command"
        if env:
            bad = next((e for e in env if not PF_ENV.match(e)), None)
            if bad:
                return f"environment prefix not allowed: {bad.split('=', 1)[0]}"
            problem = database_url_problem(env)
            if problem:
                return problem
            if not documented_command(rest, allow_runner=False):
                return f"only documented test commands accept an environment prefix: {rest[0]}"
            continue
        read_problem = check_read_only(words)
        if read_problem is None:
            continue
        if documented_command(rest):
            continue
        if not read_problem.startswith("command not allowed"):
            return read_problem  # the real reason (credentials, recursive diff...), not a vague one
        return f"command not allowed for pf-agt-tester: {rest[0]}"
    return None


def block(message: str) -> int:
    print(f"tester_bash: {message}", file=sys.stderr)
    return 2


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return block("unreadable hook input; blocking")
    if not isinstance(payload, dict):
        return block("unexpected hook input; blocking")
    command = (payload.get("tool_input") or {}).get("command")
    if not isinstance(command, str):
        return block("no command in the tool input; blocking")
    problem = check(command)
    return block(problem) if problem else 0


def guarded_main() -> int:
    try:
        return main()
    except Exception as error:  # fail closed: an uncaught error would not block the call
        return block(f"internal error, blocking: {type(error).__name__}")


if __name__ == "__main__":
    sys.exit(guarded_main())
