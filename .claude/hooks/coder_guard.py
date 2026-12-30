#!/usr/bin/env python3
"""PreToolUse hook for pf-agt-coder (matcher `Bash|Edit|Write`).

Reads the tool call JSON from stdin and exits 2 (block) when the call would break a
rule that every agent shares. It is a guard against accidents and prompt-injected
misuse, not a sandbox: a deny-list over shell text cannot stop a program that
deliberately builds a command at run time (`python3 -c ...`). The real boundaries are
branch protection, the absence of credentials in the workspace, and the post-run scope
check proposed in docs/agents/scope-check-proposal.md.

Edit/Write: the target, after resolving symlinks, must be inside the workspace
(`CLAUDE_PROJECT_DIR`). `.claude/` and `improvements/records/` are editable (owner decision,
2026-12-13) except the guard itself, defined in `hook_shell.GUARD_FILES`: `settings*.json`, every adapter in
`agents/`, every module next to the hooks, the tests of the guards, everything under `.agents/` (role bodies, shared rules, triggers and catalog: the adapters only say "read the role", so an edit is live behavior) and `sync-agents.py`; file-writing
commands may not name the folders that hold them (`GUARD_DIRS`). Paths inside any `.git` directory are blocked too.

Bash is blocked when it contains any of:
  - `&` as a background operator, multi-line input, command substitution, or a
    redirection into a protected or out-of-workspace path;
  - git other than the read-only allowlist (status, diff, log, show, ...): every git write, including
    stage, commit, branch, push, checkout and restore, belongs to `pf-agt-git` (IMP-054), with its own guard;
  - gh (every form, including `gh pr create`, which belongs to `pf-agt-git`), gcloud, gsutil, bq, psql, sudo, and
    `docker push|login`, `npm publish`;
  - clasp other than status/pull/deployments/versions/logs, and `make push`;
  - applying migrations: alembic `upgrade`, `downgrade` or `stamp`, and the make targets that wrap them
    (`make migrate|rollback|stamp|local-up-real|local-restart-real`): pf-db documents
    `make migrate` but it runs against whatever `DATABASE_URL` the environment holds,
    so it is not provably local;
  - a file-writing command or redirection aimed at a guard file or the folders holding it;
  - file-writing commands (cp, mv, rm, tee, touch, mkdir, sed -i, ...) aimed outside
    the workspace;
  - a `*_DATABASE_URL=` assignment whose host is not loopback.

Command names are matched case-insensitively (`GH`, `GIT`, `Sudo`, `ENV`, `Bash`): the
default macOS filesystem runs the real binary for any capitalization. Arguments keep
their case.

Everything the repositories document for validation stays allowed (see
tests/test_coder_guard.py, one case per documented command) except the pf-db commands
that apply migrations, listed above. Writing a migration file (`alembic revision`) is
allowed.

Contract and acceptance tests belong to pf-agt-tester: `modules/*/tests/contract/` and
`modules/*/tests/acceptance/` (and `scripts/quality/tests/`) can be read and run but not written (Edit/Write tools,
redirections, file-writing commands, `git checkout|restore|rm|mv`). Path matching uses
realpath and casefold. Pathspec magic (`:`-prefixed) and `--pathspec-from-file` on those
git subcommands fail closed because the hook cannot resolve them.

Known gaps (see docs/agents/hardening-status.md, item 1): ancestors of those folders
(`rm -r tests`), a glob whose wildcard sits in the protected name (`rm tests/contr*/a.py`),
`find -delete` and `find -exec rm`, `xargs rm`, `unlink`/`shred`/`patch`, `curl -o`, `wget -O`,
`tar -x -C`, `unzip -d`, `pushd` (only `cd` is followed), and a program started by an allowed
command, which can write anywhere the OS lets it.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import sys

sys.path.append(os.path.dirname(os.path.realpath(__file__)))  # after the standard library

try:  # an import error exits 1, which does not block: fail closed instead
  from hook_shell import (  # noqa: E402
    UNSUPPORTED,
    GUARD_DIRS,
    GUARD_FILES,
    Segment,
    basename,
    database_url_problem,
    path_problem,
    short_cluster_has,
    split_segments,
    suspicious_command_word,
    unwrap,
  )
  from readonly_bash import credential_problem  # noqa: E402
except Exception as import_error:
    print(f"coder_guard: cannot load helpers ({type(import_error).__name__}); blocking", file=sys.stderr)
    sys.exit(2)

# Owner decision (2026-12-13): pf-agt-coder may edit `.claude/` and `improvements/records/`, except
# the files that make this guard work (below). Nothing else is path-protected.
PROTECTED: tuple[str, ...] = ()
GUARD_MESSAGE = "the guard, its helpers, tests and settings, and everything under .agents are not editable by pf-agt-coder"
ANY_DATABASE_URL = re.compile(r"(?:^|[\s;&|])(?:export\s+)?[A-Z0-9_]*DATABASE_URL=")

BLOCKED_COMMANDS = {
    "gh", "gcloud", "gsutil", "bq", "psql", "sudo", "su", "doas", "twine",
}
GIT_ALLOWED = {
    "status", "diff", "log", "show", "rev-parse", "ls-files", "blame", "shortlog",
    "cat-file", "ls-tree", "describe", "merge-base", "grep", "check-ignore", "diff-tree",
    "show-ref", "version", "help",
}
GIT_GLOBAL_SAFE = {"--no-pager", "-P", "--no-optional-locks"}
# --no-index reads any directory, ignoring .gitignore and the credential name checks.
GIT_BLOCKED_PREFIXES = ("--output", "--open-files-in-pager", "--no-index")
# `scripts/quality/tests/` holds the pf-base evidence-script tests (IMP-064), written by pf-agt-tester.
CONTRACT_DIR = re.compile(r"^(?:modules/[^/]+/tests/(?:contract|acceptance)|scripts/quality/tests)(?:/|$)")
CONTRACT_MESSAGE = "contract and acceptance tests belong to pf-agt-tester; pf-agt-coder may read and run them but not write"
CLASP_ALLOWED = {"status", "pull", "deployments", "versions", "logs", "help"}
CLASP_SAFE_FLAGS = {"--version", "-v", "--help", "-h"}
ALEMBIC_BLOCKED = {"upgrade", "downgrade", "stamp"}
MAKE_BLOCKED = {"migrate", "rollback", "stamp", "local-up-real", "local-restart-real", "push",
                "seed-real", "downgrade-check", "seed-real-check"}  # IMP-044: they create, load and drop databases; CI and the owner run them
NPM_BLOCKED = {
    "publish", "unpublish", "login", "adduser", "token", "owner", "deprecate", "dist-tag",
}
WRITER_COMMANDS = {
    "cp", "mv", "rm", "rmdir", "tee", "touch", "mkdir", "ln", "install", "rsync",
    "chmod", "chown", "truncate", "dd",
}
# `cd` is followed so relative paths resolve where the shell will be.


def block(message: str) -> int:
    print(f"coder_guard: {message}", file=sys.stderr)
    return 2


def blocked_option(word: str, prefixes: tuple[str, ...]) -> bool:
    """True if `word` is a blocked option or an abbreviation of one (`--open`)."""
    name = word.split("=", 1)[0]
    return any(
        word.startswith(p) or (len(name) >= 3 and name.startswith("--") and p.startswith(name))
        for p in prefixes
    )


def contract_write_problem(word: str, root: str, base: str | None) -> str | None:
    """Reason `word` (a path, or `opt=path`) points into a contract or acceptance test folder."""
    if not root:
        return None
    for candidate in ([] if word.startswith("-") else [word]) + ([word.split("=", 1)[1]] if "=" in word else []):
        expanded = os.path.expanduser(candidate)
        if not os.path.isabs(expanded):
            expanded = os.path.join(base or root, expanded)
        relative = os.path.relpath(os.path.realpath(expanded), os.path.realpath(root)).replace("\\", "/")
        if CONTRACT_DIR.match(relative.casefold()):
            return f"{CONTRACT_MESSAGE}: {word}"
    return None


def check_git(args: list[str], root: str, base: str | None) -> str | None:
    index = 0
    while index < len(args) and args[index].startswith("-"):
        option = args[index]
        if option == "-C" and index + 1 < len(args):
            problem = path_problem(args[index + 1], root, base, PROTECTED)
            if problem:
                return f"git -C target not allowed: {problem}"
            # git applies -C to the pathspecs that follow, so the later checks must too.
            base = os.path.realpath(os.path.join(base or root, os.path.expanduser(args[index + 1])))
            index += 2
            continue
        if option not in GIT_GLOBAL_SAFE:
            return f"git global option not allowed: {option}"
        index += 1
    subcommand = args[index] if index < len(args) else ""
    rest = args[index + 1:]
    if subcommand not in GIT_ALLOWED:
        return f"git subcommand not allowed: {subcommand or '(none)'}"
    if any(blocked_option(w, ("--no-index",)) for w in rest):
        return "git --no-index reads outside git's ignore rules and is not allowed"
    if any(blocked_option(w, GIT_BLOCKED_PREFIXES) for w in rest) or (
        subcommand == "grep" and any(w == "-O" or short_cluster_has(w, "O") for w in rest)
    ):
        return "git option that writes a file or runs a program is not allowed"
    return None


def check_clasp(args: list[str]) -> str | None:
    subcommand = next((a for a in args if not a.startswith("-")), None)
    if subcommand is None:
        if all(a in CLASP_SAFE_FLAGS for a in args):
            return None
        return "clasp option not allowed"
    if subcommand not in CLASP_ALLOWED:
        return f"clasp {subcommand} publishes or changes a remote project and is not allowed"
    return None


def guard_write_problem(word: str, root: str, base: str | None, directories: bool = False) -> str | None:
    """Reason `word` (a path, or `opt=path`) is a guard file, or with `directories` a folder holding one."""
    if not root:
        return None
    for candidate in ([] if word.startswith("-") else [word]) + ([word.split("=", 1)[1]] if "=" in word else []):
        expanded = os.path.expanduser(candidate)
        if not os.path.isabs(expanded):
            expanded = os.path.join(base or root, expanded)
        relative = os.path.relpath(os.path.realpath(expanded), os.path.realpath(root)).replace("\\", "/").casefold()
        if GUARD_FILES.match(relative) or (directories and relative in GUARD_DIRS):
            return f"{GUARD_MESSAGE}: {word}"
    return None


def outside_workspace(word: str, root: str, base: str | None) -> bool:
    looks_like_path = word.startswith(("/", "~", "..")) or "/../" in word
    if not looks_like_path or word == "/dev/null":
        return False
    return path_problem(word, root, base, ()) is not None


GREP_FAMILY = {"grep", "egrep", "fgrep", "ugrep", "ug", "rgrep"}


def recursive_grep(command: str, args: list[str]) -> bool:
    if command not in GREP_FAMILY:
        return False
    def long_recursive(word: str, following: str) -> bool:
        # GNU grep accepts unambiguous abbreviations (`--rec`, `--directories=rec`).
        name, _, value = word.partition("=")
        value = value or following
        return name.startswith(("--rec", "--dereference-r")) or (
            len(name) >= 5 and "--directories".startswith(name) and "recurse".startswith(value) and bool(value)
        )

    return command == "rgrep" or any(
        short_cluster_has(w, "rR") or (w == "-d" and nxt == "recurse") or long_recursive(w, nxt)
        for w, nxt in zip(args, args[1:] + [""])
    )


def check_words(words: list[str], root: str, base: str | None) -> str | None:
    # Lowercase only the command word (see the module docstring); arguments keep their case.
    command, args = basename(words[0]).lower(), words[1:]
    if command in BLOCKED_COMMANDS:
        return f"{command} is not allowed"
    problem = credential_problem(command, args)  # first: git and clasp return early below
    if problem:
        return problem
    if any(w.endswith("hooks/pf_cloud_read.py") for w in args):
        return "the cloud read wrapper is for pf-agt-cloud-auditor only"
    if any(w.endswith("hooks/pf_cloud_operate.py") for w in args):
        return "the cloud operator wrapper is for pf-agt-cloud-operator only"
    if recursive_grep(command, args):
        return "recursive grep can read credential files (it ignores .gitignore); use rg"
    if command.startswith("python") and args[:2] == ["-m", "alembic"]:
        command, args = "alembic", args[2:]
    if command == "git":
        return check_git(args, root, base)
    if command == "clasp":
        return check_clasp(args)
    if command == "alembic" and ALEMBIC_BLOCKED.intersection(args):
        return "alembic upgrade/downgrade/stamp is not allowed"
    if command == "make" and MAKE_BLOCKED.intersection(args):
        return "this make target applies migrations or publishes and is not allowed"
    if command in {"docker", "docker-compose", "podman"} and (
        "psql" in args or args[:1] in (["push"], ["login"])
    ):
        return f"{command} psql/push/login is not allowed"
    if command in {"npm", "pnpm", "yarn"} and NPM_BLOCKED.intersection(args[:1]):
        return f"{command} {args[0]} is not allowed"
    if command == "uv" and args[:1] == ["publish"]:
        return "uv publish is not allowed"
    if command in WRITER_COMMANDS or (
        command in {"sed", "perl"}
        and any(w.startswith("--in-place") or short_cluster_has(w, "i") for w in args)
    ):
        for word in args:
            if outside_workspace(word, root, base):
                return f"file-writing command aimed outside the workspace: {word}"
            problem = contract_write_problem(word, root, base) or guard_write_problem(word, root, base, True)
            if problem:
                return problem
    return None


def check_segment(segment: Segment, root: str, base: str | None, depth: int) -> str | None:
    for target in segment.write_targets:
        if target == "/dev/null":
            continue
        problem = path_problem(target, root, base, PROTECTED)
        if problem:
            return f"redirection target not allowed: {problem}"
        problem = contract_write_problem(target, root, base) or guard_write_problem(target, root, base)
        if problem:
            return problem
    for target in segment.read_targets:
        problem = credential_problem("cat", [target])
        if problem:
            return problem
    unwrapped = unwrap(segment.words)
    if unwrapped.nested == [UNSUPPORTED]:
        return "a command that hides what it runs (env -S/-C, a shell reading stdin) is not allowed"
    for name in (segment.words[0], *unwrapped.words[:1]):
        if suspicious_command_word(name):
            return f"command name built by the shell is not allowed: {name}"
    problem = database_url_problem(unwrapped.env + [w for w in segment.words if ANY_DATABASE_URL.search(" " + w)])
    if problem:
        return problem
    for word in segment.words + segment.read_targets + segment.write_targets:
        if basename(word) == "push-target.sh":
            return "push-target.sh publishes to Apps Script and is not allowed"
    if unwrapped.words:
        problem = check_words(unwrapped.words, root, base)
        if problem:
            return problem
    for line in unwrapped.nested:
        problem = check_command(line, root, base, depth + 1)
        if problem:
            return problem
    return None


def check_command(command: str, root: str, base: str | None, depth: int = 0) -> str | None:
    if depth > 4:
        return "commands nested too deeply"
    segments, problem = split_segments(command, allow_redirects=True)
    if problem:
        return problem
    for segment in segments:
        if basename(segment.words[0]).lower() == "cd":
            if len(segment.words) != 2:
                return "cd takes exactly one path"
            problem = path_problem(segment.words[1], root, base, PROTECTED)
            if problem:
                return f"cd target not allowed: {problem}"
            base = os.path.realpath(os.path.join(base or root, os.path.expanduser(segment.words[1])))
            continue
        problem = check_segment(segment, root, base, depth)
        if problem:
            return problem
    return None


def check_bash(command: str, root: str, cwd: str | None) -> str | None:
    if not root:
        return "CLAUDE_PROJECT_DIR is not set; blocking"
    if cwd and path_problem(cwd, root, None, PROTECTED):
        return f"working directory is protected or outside the workspace: {cwd}"
    return check_command(command, root, cwd)


def check_edit(path: str, root: str, cwd: str | None) -> str | None:
    return path_problem(path, root, cwd, PROTECTED) or contract_write_problem(path, root, cwd) or guard_write_problem(path, root, cwd)


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return block("unreadable hook input; blocking")
    if not isinstance(payload, dict):
        return block("unexpected hook input; blocking")
    tool = payload.get("tool_name")
    tool_input = payload.get("tool_input") or {}
    cwd = payload.get("cwd") if isinstance(payload.get("cwd"), str) else None
    root = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if tool == "Bash":
        command = tool_input.get("command")
        if not isinstance(command, str):
            return block("no command in the tool input; blocking")
        problem = check_bash(command, root, cwd)
    elif tool in {"Edit", "Write", "MultiEdit", "NotebookEdit"}:
        path = tool_input.get("file_path") or tool_input.get("notebook_path")
        if not isinstance(path, str) or not path:
            return block("no file_path in the tool input; blocking")
        problem = check_edit(path, root, cwd)
    else:
        return block(f"unexpected tool {tool!r}; blocking")
    return block(problem) if problem else 0


def guarded_main() -> int:
    try:
        return main()
    except Exception as error:  # fail closed: an uncaught error would not block the call
        return block(f"internal error, blocking: {type(error).__name__}")


if __name__ == "__main__":
    sys.exit(guarded_main())
