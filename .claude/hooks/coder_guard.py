#!/usr/bin/env python3
"""PreToolUse hook for pf-coder (matcher `Bash|Edit|Write`).

Reads the tool call JSON from stdin and exits 2 (block) when the call would break a
rule that every agent shares. It is a guard against accidents and prompt-injected
misuse, not a sandbox: a deny-list over shell text cannot stop a program that
deliberately builds a command at run time (`python3 -c ...`). The real boundaries are
branch protection, the absence of credentials in the workspace, and the post-run scope
check proposed in docs/agents/scope-check-proposal.md.

Edit/Write: the target, after resolving symlinks, must be inside the workspace
(`CLAUDE_PROJECT_DIR`). `.claude/` and `improvements/records/` are editable (owner decision,
2026-12-13) except the guard itself: `settings*.json`, `agents/pf-coder.md`, `hooks/coder_guard.py`,
`hooks/readonly_bash.py`, `hooks/hook_shell.py` and their tests (`GUARD_FILES`); file-writing commands
may not name the folders that hold them (`GUARD_DIRS`). Paths inside any `.git` directory are blocked too.

Bash is blocked when it contains any of:
  - `&` as a background operator, multi-line input, command substitution, or a
    redirection into a protected or out-of-workspace path;
  - git other than an allowlist: read, stage, and (on an explicit user command, per
    pf-coder.md) commit, push, branch, switch, checkout, merge, rebase, tag, stash,
    fetch, pull, reset, cherry-pick, revert. Never config, remote, clean, hooks
    bypass (`--no-verify`), `reset --hard`, or a force/delete/mirror/prune push;
  - gh (except the one `gh pr create` form below), gcloud, gsutil, bq, psql, sudo, and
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

The one gh form allowed is `[unset <proxy/CA vars> &&] gh pr create <flags>` as the whole
command line (see `parse_gh_pr_create`): literal `gh`, no wrapper or nesting, required
`--repo mrturo-pf/<name> --head <branch> --base main --title <t> --body <b>`, optional
`--draft`, no other flag. When the line matches, the hook exits 0 and prints a
`permissionDecision: "ask"` JSON so the user is always prompted; every other gh use stays
blocked.

Command names are matched case-insensitively (`GH`, `GIT`, `Sudo`, `ENV`, `Bash`): the
default macOS filesystem runs the real binary for any capitalization. Arguments keep
their case.

Everything the repositories document for validation stays allowed (see
tests/test_coder_guard.py, one case per documented command) except the pf-db commands
that apply migrations, listed above. Writing a migration file (`alembic revision`) is
allowed.

Contract and acceptance tests belong to pf-tester: `modules/*/tests/contract/` and
`modules/*/tests/acceptance/` can be read and run but not written (Edit/Write tools,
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
import shlex
import sys

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))

try:  # an import error exits 1, which does not block: fail closed instead
  from hook_shell import (  # noqa: E402
    UNSUPPORTED,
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

# Owner decision (2026-12-13): pf-coder may edit `.claude/` and `improvements/records/`, except
# the files that make this guard work (below). Nothing else is path-protected.
PROTECTED: tuple[str, ...] = ()
# The guard, the helpers it imports, its tests, the settings that register it, and the adapter whose
# frontmatter attaches it: editing any of them would let the agent lift its own limits.
# Every adapter and every module next to the hooks counts: python puts the script's folder first on
# sys.path, so a new `hooks/json.py` would replace the standard library module for the next hook.
GUARD_FILES = re.compile(
    r"^\.claude/(?:settings[^/]*\.json|agents/[^/]+\.md"
    r"|hooks/[^/]+\.py"
    r"|hooks/tests/test_(?:coder_guard|hook_shell|pf_cloud_read)[^/]*\.py)$"
)
# Directories that contain those files: a file-writing command on one could delete or replace them.
GUARD_DIRS = {".claude", ".claude/agents", ".claude/hooks", ".claude/hooks/tests"}
GUARD_MESSAGE = "the guard, its helpers, tests and settings, and pf-coder.md are not editable by pf-coder"
ANY_DATABASE_URL = re.compile(r"(?:^|[\s;&|])(?:export\s+)?[A-Z0-9_]*DATABASE_URL=")

BLOCKED_COMMANDS = {
    "gh", "gcloud", "gsutil", "bq", "psql", "sudo", "su", "doas", "twine",
}
# The only gh form pf-coder may run: `gh pr create`, behind a hook-driven user prompt.
GH_UNSET_ALLOWED = {
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy",
    "SSL_CERT_FILE", "_SSL_CERT_FILE",
}
GH_REQUIRED_FLAGS = ("--repo", "--head", "--base", "--title", "--body")
GH_REPO = re.compile(r"mrturo-pf/[A-Za-z0-9][A-Za-z0-9._-]*")
GH_HEAD = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]*")
GH_ASK_REASON = "pf-coder wants to open a pull request; confirm the user commanded it"
GIT_ALLOWED = {
    "status", "diff", "log", "show", "rev-parse", "ls-files", "blame", "shortlog",
    "cat-file", "ls-tree", "describe", "merge-base", "grep", "add", "rm", "mv",
    "restore", "checkout", "check-ignore", "diff-tree", "show-ref", "version", "help",
    # history, branch, and remote operations: only on an explicit user command (see pf-coder.md)
    "commit", "push", "branch", "switch", "merge", "rebase", "tag", "stash", "fetch",
    "pull", "reset", "cherry-pick", "revert",
}
NO_VERIFY = ("--no-verify",)
PUSH_DESTRUCTIVE = ("--force", "--delete", "--mirror", "--prune")
GIT_GLOBAL_SAFE = {"--no-pager", "-P", "--no-optional-locks"}
# --no-index reads any directory, ignoring .gitignore and the credential name checks.
GIT_BLOCKED_PREFIXES = ("--output", "--open-files-in-pager", "--no-index")
CONTRACT_DIR = re.compile(r"^modules/[^/]+/tests/(?:contract|acceptance)(?:/|$)")
CONTRACT_MESSAGE = "contract and acceptance tests belong to pf-tester; pf-coder may read and run them but not write"
# git subcommands that write files named by pathspecs.
GIT_WRITERS = {"rm", "mv", "restore", "checkout"}
# Pathspecs that mean "the whole repository": they would discard other agents' work.
WHOLE_TREE = {".", "./", "*", ":/", ":/*", ":(top)"}
CLASP_ALLOWED = {"status", "pull", "deployments", "versions", "logs", "help"}
CLASP_SAFE_FLAGS = {"--version", "-v", "--help", "-h"}
ALEMBIC_BLOCKED = {"upgrade", "downgrade", "stamp"}
MAKE_BLOCKED = {"migrate", "rollback", "stamp", "local-up-real", "local-restart-real", "push"}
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
    if subcommand in {"checkout", "restore", "rm"} and WHOLE_TREE.intersection(rest):
        return f"git {subcommand} on the whole tree is not allowed; name the files"
    if any(blocked_option(w, NO_VERIFY) for w in rest) or (
        subcommand == "commit" and any(short_cluster_has(w, "n") for w in rest if not w.startswith("--"))
    ):
        return "skipping git hooks (--no-verify) is not allowed"
    if subcommand == "push" and any(
        blocked_option(w, PUSH_DESTRUCTIVE) or short_cluster_has(w, "fd") or w.startswith(("+", ":"))
        for w in rest
    ):
        return "force, delete, mirror, prune, and `+`/`:` refspecs on git push are not allowed"
    if subcommand == "reset" and "--hard" in rest:
        return "git reset --hard discards work and is not allowed"
    if subcommand in GIT_WRITERS:
        for word in rest:
            if word.startswith(":") or blocked_option(word, ("--pathspec-from-file",)):
                return f"git pathspec magic or a pathspec file on `git {subcommand}` cannot be checked: {word}"
            problem = contract_write_problem(word, root, base) or guard_write_problem(word, root, base, True)
            if problem:
                return problem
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


def gh_flag_problem(args: list[str]) -> str | None:
    """Validate the words after `gh pr create`: long flags only, each once, no positionals."""
    seen: dict[str, str] = {}
    index = 0
    while index < len(args):
        word = args[index]
        index += 1
        if not word.startswith("--") or word == "--":
            return f"gh pr create accepts only long flags, not: {word}"
        name, has_value, value = word.partition("=")
        if name in seen:
            return f"gh pr create flag repeated: {name}"
        if name == "--draft":
            if has_value:
                return "gh pr create --draft takes no value"
            seen[name] = ""
            continue
        if name not in GH_REQUIRED_FLAGS:
            return f"gh pr create flag not allowed: {name}"
        if not has_value:
            if index >= len(args):
                return f"gh pr create flag without a value: {name}"
            value = args[index]  # a value may start with `--`: it is the literal value
            index += 1
        seen[name] = value
    missing = [flag for flag in GH_REQUIRED_FLAGS if flag not in seen]
    if missing:
        return f"gh pr create requires {', '.join(missing)}"
    if not GH_REPO.fullmatch(seen["--repo"]):
        return "gh pr create --repo must be mrturo-pf/<repository>"
    if not GH_HEAD.fullmatch(seen["--head"]):
        return "gh pr create --head must be a plain branch name"
    if seen["--base"] != "main":
        return "gh pr create --base must be main"
    for flag in ("--title", "--body"):
        text = seen[flag]
        if not text.strip() or "\n" in text or "\r" in text:
            return f"gh pr create {flag} must be a non-empty single line"
        if "@" in text:
            return f"gh pr create {flag} may not contain @ (it notifies a real person)"
    return None


def gh_separators_ok(command: str, expected: int) -> bool:
    """Only `&&` (expected times) and no redirection, pipe, group or other operator."""
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return False
    return [t for t in tokens if t and all(c in "();<>|&" for c in t)] == ["&&"] * expected


def parse_gh_pr_create(command: str) -> tuple[bool, str | None]:
    """Return (is_attempt, problem) for a whole command line at the top level.

    An attempt is a last segment whose command word is literally `gh` (any case, no path)
    followed by `pr create`. Anything else returns (False, None) and falls through to the
    normal rules, which block gh. An attempt returns a problem unless the whole line is
    `[unset <allowed vars> &&] gh pr create <valid flags>`.
    """
    segments, problem = split_segments(command, allow_redirects=True)
    if problem or not segments:
        return False, None
    last = segments[-1]
    if "/" in last.words[0] or last.words[0].lower() != "gh" or last.words[1:3] != ["pr", "create"]:
        return False, None
    if len(segments) > 2 or not gh_separators_ok(command, len(segments) - 1):
        return True, "gh pr create must be the whole command, optionally after `unset <proxy vars> &&`"
    if last.write_targets or last.read_targets:
        return True, "gh pr create may not use redirections"
    if len(segments) == 2:
        first = segments[0]
        if (
            first.words[0] != "unset"
            or len(first.words) < 2
            or not set(first.words[1:]) <= GH_UNSET_ALLOWED
            or first.write_targets
            or first.read_targets
        ):
            return True, "only `unset` of the proxy and CA variables may precede gh pr create"
    return True, gh_flag_problem(last.words[3:])


def check_words(words: list[str], root: str, base: str | None, allow_gh: bool = False) -> str | None:
    # Lowercase only the command word (see the module docstring); arguments keep their case.
    command, args = basename(words[0]).lower(), words[1:]
    if command in BLOCKED_COMMANDS and not (allow_gh and command == "gh"):
        return f"{command} is not allowed"
    problem = credential_problem(command, args)  # first: git and clasp return early below
    if problem:
        return problem
    if any(w.endswith("hooks/pf_cloud_read.py") for w in args):
        return "the cloud read wrapper is for pf-cloud-reader only"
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


def check_segment(segment: Segment, root: str, base: str | None, depth: int, allow_gh: bool = False) -> str | None:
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
        problem = check_words(unwrapped.words, root, base, allow_gh)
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
    gh_form = False
    if depth == 0:  # nested lines (bash -c, eval, find -exec) never get the gh exemption
        gh_form, problem = parse_gh_pr_create(command)
        if problem:
            return problem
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
        problem = check_segment(segment, root, base, depth, allow_gh=gh_form and segment is segments[-1])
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


def ask_user(reason: str) -> int:
    """Exit 0 with a PreToolUse `ask` decision: Claude Code prompts the user before the call."""
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": reason,
        }
    }))
    return 0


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
        if not problem and parse_gh_pr_create(command) == (True, None):
            return ask_user(GH_ASK_REASON)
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
