#!/usr/bin/env python3
"""PreToolUse hook for read-only PF agents: allow only read-only Bash commands.

Reads the tool call JSON from stdin. Exits 2 (block) unless every command in the
line is on the read-only allowlist and uses no option that writes a file or runs
another program. Commands may be joined with `|`, `&&`, `||`, and `;`. Every other
shell operator (`&`, redirections, subshells), command substitution, multi-line
input, and unknown commands are blocked. The only redirections allowed are
`2>/dev/null` and `2>&1`.

Tokenization is quote-aware (shlex with punctuation_chars), so an operator inside a
quoted argument is not treated as an operator, and an unquoted one is never hidden
inside a word.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys

READ_ONLY = {
    "ls", "cat", "head", "tail", "wc", "rg", "sort", "uniq", "cut", "tr",
    "pwd", "stat", "file", "diff", "basename", "dirname", "realpath", "find", "git",
}
GIT_READ_ONLY = {
    "log", "status", "diff", "show", "rev-parse", "ls-files", "blame", "shortlog",
    "cat-file", "ls-tree", "describe", "merge-base",
}
# Options before the git subcommand that are safe. One `-C <path>` is also allowed (git
# applies repeated ones cumulatively) when the path resolves inside the workspace
# (CLAUDE_PROJECT_DIR) or is the sibling `../gcp-scheduler-runner` checkout (owner-approved),
# always with read-only subcommands.
# Anything else (-c, --exec-path, --git-dir, --work-tree,
# --config-env, ...) is blocked.
GIT_GLOBAL_ALLOWED = {"--no-pager"}
# git options that write a file or run an external program.
# --no-index diffs any directory, ignoring .gitignore and the credential name checks.
GIT_BLOCKED_PREFIXES = ("--output", "--ext-diff", "--textconv", "--filters", "--no-index")
FIND_BLOCKED_PREFIXES = ("-exec", "-ok", "-delete", "-fprint", "-fls")
RG_BLOCKED_PREFIXES = ("--pre", "--hostname-bin")
SORT_BLOCKED_PREFIXES = ("--output", "--compress-program")
FILE_BLOCKED_PREFIXES = ("--compile",)
TAIL_BLOCKED_PREFIXES = ("--follow", "--retry")
# Credential file names. Only path-shaped parts are checked (no regex characters), so a
# search pattern such as `credentials` or `\.pem` is not a false positive.
SECRET_NAME = re.compile(
    r"^\.env(?!\.(?:example|sample|template)$)|^\.(?:npmrc|netrc|pgpass|htpasswd)$|^id_(?:rsa|dsa|ecdsa|ed25519)"
    r"|\.(?:pem|key|p12|pfx|jks|p8|keystore|tfvars|tfstate|env)$|(?:(?:^|[-_.])keys?|(?-i:[a-z]Key))\.json$|^\.pypirc$|^\.clasprc|^(?:adc\.json|access_tokens\.db)$"
    r"|(?:^|[-_.])credentials?\.(?:json|ya?ml|toml|ini|conf|cfg|db|csv|txt|xml|properties)$",
    re.IGNORECASE,
)
# Directories whose files are credentials: searching one lists them all (`rg . ~/.ssh`).
SECRET_DIRS = {"secrets", ".ssh", ".aws", ".gnupg", ".kube", ".docker", "pf-agent-gcloud", "pf-agent-neon", "gcloud", "pf-agent-operator"}
PATH_PART = re.compile(r"^[\w.@+~-]+$")
# Commands that read the files named on the command line: a glob could expand to a
# credential file. rg is handled apart (their pattern may contain `*`).
GLOB_CHARS = set("*?[")
GLOB_READERS = {"cat", "head", "tail", "wc", "diff", "stat", "file", "sort", "realpath", "cut"}
# shortcut: a glob given to find, git, or ls is not blocked; revisit if agents misuse it.
# The rg pattern is exempt from the name checks (`rg process.env`); operands are not.
# rg options that take a separate value, so the next word is not the pattern.
# Commands whose first plain word is a search pattern (grep family is only reachable via pf-agt-coder).
SEARCH_COMMANDS = {"rg", "grep", "egrep", "fgrep", "ugrep", "ug"}
SEARCH_VALUE_OPTIONS = {"-A", "-B", "-C", "-m", "-t", "-T", "-d", "-M", "-j", "--max-count", "--context",
                        "--after-context", "--before-context", "--type", "--max-depth"}
# Options that make a search read hidden, ignored, or nested files.
RG_OPEN_PREFIXES = ("--hidden", "--no-ignore", "--unrestricted", "--glob", "--iglob")

# uniq options that take a separate numeric argument.
UNIQ_ARG_OPTIONS = {"-f", "-s", "-w"}

# Agents this hook guards.
READ_ONLY_AGENTS = {
    "pf-agt-orchestrator", "pf-agt-code-explorer", "pf-agt-planner", "pf-agt-diff-reviewer", "pf-agt-tech-lead",
    "pf-agt-sec-reviewer", "pf-agt-architect", "pf-agt-finance-reviewer", "pf-agt-cloud-auditor", "pf-agt-git",
}
# Agents that carry their own Bash hook (coder_guard, tester_bash). Only these pass here:
# every other agent type, built-in or unknown, gets the full check (fail closed).
OWN_HOOK_AGENTS = {"pf-agt-coder", "pf-agt-tester"}
# The one agent that may run one extra form: the whole line `python3 -I <wrapper> <plain args>`.
CLOUD_READER = "pf-agt-cloud-auditor"
WRAPPER = ".claude/hooks/pf_cloud_read.py"
WRAPPER_LINE = re.compile(r"^python3 -I (\S+)((?: [A-Za-z0-9_.=-]+)*)$")

# The agent that publishes (IMP-054). Its git and gh write forms are decided by git_guard.py, imported
# lazily so that a broken guard blocks this agent only; any other line gets the read-only rules.
PF_GIT = "pf-agt-git"

# The agent that operates Cloud Scheduler (IMP-055). It is NOT read-only, so it is not in READ_ONLY_AGENTS: it has
# its own set, and the drift test counts it. Its one extra form (the wrapper line) is decided by operator_guard.py,
# imported lazily; every other line gets the read-only rules.
OPERATOR_AGENTS = {"pf-agt-cloud-operator"}

SEPARATOR_TOKENS = {"|", "&&", "||", ";"}
# Harmless stderr redirections, removed before tokenizing.
ALLOWED_REDIRECTIONS = re.compile(r"(?<!\S)2>(?:/dev/null|&1)(?=\s|$|[;|&])")


def expansion_problem(command: str) -> str | None:
    """Reject text the shell would expand after the hook has read it.

    The hook sees literal words, so `-${X}delete`, `--{output=x,reverse}` or `$G push`
    look harmless and become something else in the shell. `$` is allowed inside single
    quotes and before a space, a quote, or the end; braces only when they do not make
    a list or a range (`{}` as in `find -exec` stays legal).
    """
    in_single = in_double = False
    index = 0
    while index < len(command):
        char = command[index]
        if in_single:
            in_single = char != "'"
        elif char == "\\":
            index += 1
        elif char == "'" and not in_double:
            in_single = True
        elif char == '"':
            in_double = not in_double
        elif char == "$":
            following = command[index + 1:index + 2]
            if following and (following.isalnum() or following in "_{(!@*#?$-'"):
                return "variable and parameter expansion is not allowed"
        elif char == "{" and not in_double:
            end = command.find("}", index)
            body = command[index + 1:end] if end != -1 else command[index + 1:]
            if "," in body or ".." in body:
                return "brace expansion is not allowed"
        index += 1
    return None


def block(reason: str) -> int:
    print(f"read-only agent: {reason}", file=sys.stderr)
    return 2


def ask(reason: str) -> int:
    """Exit 0 with a PreToolUse `ask` decision: Claude Code prompts the user. Never an `allow` decision."""
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
            "permissionDecisionReason": reason,
        }
    }))
    return 0


def short_cluster_has(word: str, letters: str) -> bool:
    """True if `word` is a short-option cluster (e.g. `-ro`) containing any letter."""
    return (
        word.startswith("-")
        and not word.startswith("--")
        and any(letter in word[1:] for letter in letters)
    )


def has_prefix(words: list[str], prefixes: tuple[str, ...]) -> bool:
    """True if a word starts with a blocked option or abbreviates a blocked long one.

    GNU and BSD `getopt_long` accept any unique prefix of a long option (`--out` for
    `--output`), so a long word of three or more characters that is a prefix of a
    blocked long option is blocked too, even when it would be ambiguous.
    """
    for word in words:
        name = word.split("=", 1)[0]
        for prefix in prefixes:
            if word.startswith(prefix):
                return True
            if prefix.startswith("--") and name.startswith("--") and len(name) >= 3:
                if prefix.startswith(name):
                    return True
    return False


def inside_workspace(path: str) -> bool:
    root = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if not root:
        return False
    target = os.path.realpath(os.path.join(root, os.path.expanduser(path)))
    real_root = os.path.realpath(root)
    return target == real_root or target.startswith(real_root + os.sep)


RUNNER_SIBLING = "gcp-scheduler-runner"


def inside_runner(path: str) -> bool:
    """True when `path` is the sibling runner checkout or below it (read-only `git -C`)."""
    root = os.environ.get("CLAUDE_PROJECT_DIR", "")
    if not root:
        return False
    runner = os.path.realpath(os.path.join(root, "..", RUNNER_SIBLING))
    target = os.path.realpath(os.path.join(root, os.path.expanduser(path)))
    return target == runner or target.startswith(runner + os.sep)


def check_git(args: list[str]) -> str | None:
    index = 0
    seen_dir = False
    while index < len(args) and args[index].startswith("-"):
        if args[index] == "-C":
            # git applies repeated -C cumulatively; each operand is checked on its own, so allow one.
            if seen_dir:
                return "git -C may be given only once"
            seen_dir = True
            if index + 1 >= len(args) or not (
                inside_workspace(args[index + 1]) or inside_runner(args[index + 1])
            ):
                return "git -C is only allowed for a path inside the workspace or the sibling runner"
            index += 2
            continue
        if args[index] not in GIT_GLOBAL_ALLOWED:
            return f"git global option not allowed: {args[index]}"
        index += 1
    subcommand = args[index] if index < len(args) else ""
    if subcommand not in GIT_READ_ONLY:
        return f"git subcommand not allowed: {subcommand or '(none)'}"
    if has_prefix(args[index + 1:], GIT_BLOCKED_PREFIXES):
        return "git option that writes a file or runs a program is not allowed"
    return None


def check_uniq(args: list[str]) -> str | None:
    # `uniq INPUT OUTPUT` writes OUTPUT; only allow it as a filter on stdin.
    expect_value = False
    for word in args:
        if expect_value:
            expect_value = False
            continue
        if word in UNIQ_ARG_OPTIONS:
            expect_value = True
            continue
        if not word.startswith("-"):
            return "uniq with a file argument is not allowed; pipe into it instead"
    return None


# Directories under the home that hold credentials or the operator's private files (IMP-055): a recursive search
# whose operand is one of them or an ANCESTOR of one (`~`, `~/.config`, `/`) would read them, because rg and find
# enter a directory named on the command line.
HOME_SECRETS = (".config/gcloud", ".config/pf-agent-operator", ".config/pf-agent-gcloud", ".config/pf-agent-neon",
                ".ssh", ".aws", ".gnupg", ".kube", ".docker")


def reaches_home_secret(arg: str) -> bool:
    if arg.startswith("-") or not arg:
        return False
    root = os.environ.get("CLAUDE_PROJECT_DIR", "") or os.getcwd()
    target = os.path.realpath(os.path.join(root, os.path.expanduser(arg)))
    home = os.path.realpath(os.path.expanduser("~"))
    for secret in HOME_SECRETS:
        full = os.path.join(home, secret)
        if full == target or full.startswith(target.rstrip(os.sep) + os.sep) or target.startswith(full + os.sep):
            return True
    return False


def secret_argument(command: str, args: list[str]) -> str | None:
    """Return an argument that names a credential file (also as `--opt=path`, `rev:path`)."""
    # rg: the first plain word is the pattern. Any other way to give it (-e, -f, attached
    # values, `--`) disables the exemption, so every word is checked as a possible file.
    pattern_index = None
    if command in SEARCH_COMMANDS and not any(
        a == "--" or a.startswith(("--regexp", "--file"))
        or (a.startswith("-") and not a.startswith("--") and set("ef") & set(a[1:]))
        for a in args
    ):
        for i, a in enumerate(args):
            if not a.startswith("-") and not (i and args[i - 1] in SEARCH_VALUE_OPTIONS):
                pattern_index = i
                break
    for index, arg in enumerate(args):
        if index == pattern_index:
            continue
        if GLOB_CHARS & set(arg):
            if command in GLOB_READERS or command in SEARCH_COMMANDS:
                return arg
        if (command in SEARCH_COMMANDS or command == "find") and reaches_home_secret(arg):
            return arg
        tail = arg.split("=", 1)[-1]
        for value in (arg, tail, tail.split(":", 1)[-1], re.sub(r"^-[A-Za-z]", "", arg)):
            parts = [p for p in re.split(r"[/:]", value) if p]
            if "/" in value and any(p.lower() in SECRET_DIRS for p in parts):
                return arg
            if any(PATH_PART.match(p) and SECRET_NAME.search(p) for p in parts):
                return arg
            pathy = "/" in value or value.startswith(".")
            if pathy and any(re.fullmatch(r"(?:.*-)?\.?credentials", p, re.I) for p in parts):
                return arg
    return None


def credential_problem(command: str, args: list[str]) -> str | None:
    """Reason a command would read a credential file, or None. Shared with coder_guard.py."""
    secret = secret_argument(command, args)
    if secret and GLOB_CHARS & set(secret):
        return (
            f"glob `{secret}` may match a credential file (.env*, *.pem, *.key, ...); "
            "if it is not one, name the files instead (rg or ls can list them)"
        )
    if secret:
        return "reading credential files (.env*, *.pem, *.key, credentials, secrets/) is not allowed"
    if command == "diff" and any(w.startswith("--rec") or short_cluster_has(w, "r") for w in args):
        return "recursive diff can read credential files; name the files"
    if command == "rg" and (
        has_prefix(args, RG_OPEN_PREFIXES)
        or any(w in ("-g", "-.") or short_cluster_has(w, "ug.") for w in args)
    ):
        return "rg options that read hidden or ignored files are not allowed"
    return None


def check_command(words: list[str]) -> str | None:
    command, args = words[0], words[1:]
    if command not in READ_ONLY:
        return f"command not allowed: {command}"
    problem = credential_problem(command, args)
    if problem:
        return problem
    if command == "git":
        return check_git(args)
    if command == "uniq":
        return check_uniq(args)
    if command == "find" and has_prefix(args, FIND_BLOCKED_PREFIXES):
        return "find with an action flag is not allowed"
    if command == "rg" and has_prefix(args, RG_BLOCKED_PREFIXES):
        return "rg --pre runs another program and is not allowed"
    if command == "sort" and (
        has_prefix(args, SORT_BLOCKED_PREFIXES) or any(short_cluster_has(w, "o") for w in args)
    ):
        return "sort with an output file or compress program is not allowed"
    if command == "file" and (
        has_prefix(args, FILE_BLOCKED_PREFIXES) or any(short_cluster_has(w, "C") for w in args)
    ):
        return "file --compile writes a file and is not allowed"
    if command == "tail" and (
        has_prefix(args, TAIL_BLOCKED_PREFIXES) or any(short_cluster_has(w, "fF") for w in args)
    ):
        return "tail --follow is not allowed"
    return None


def wrapper_line_ok(command: str) -> bool:
    """True for exactly `python3 -I <absolute wrapper path> <plain words>`: no operator, quote or glob."""
    match = WRAPPER_LINE.match(command)
    root = os.environ.get("CLAUDE_PROJECT_DIR")
    return bool(match and root and match.group(1) == os.path.join(os.path.realpath(root), WRAPPER))


def screen(command: str) -> str | None:
    """The first-stage screens: text the shell would expand or split after the hook has read it."""
    problem = expansion_problem(command)
    if problem:
        return problem
    if "\n" in command or "\r" in command:
        return "multi-line commands are not allowed"
    if "`" in command or "$(" in command or "<(" in command or ">(" in command:
        return "command substitution is not allowed"
    return None


def check(command: str) -> str | None:
    problem = screen(command)
    if problem:
        return problem
    command = ALLOWED_REDIRECTIONS.sub(" ", command)
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.commenters = ""  # a `#` inside a word is literal for the shell; shlex would drop the rest of the line
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return f"unparseable command: {command!r}"
    segment: list[str] = []
    for token in tokens + [";"]:
        if token in SEPARATOR_TOKENS:
            if segment:
                problem = check_command(segment)
                if problem:
                    return problem
            segment = []
        elif token and all(c in "();<>|&" for c in token):
            return f"shell operator not allowed: {token}"
        else:
            segment.append(token)
    return None


def main() -> int:
    try:
        payload = json.load(sys.stdin)
    except json.JSONDecodeError:
        return block("unreadable hook input; blocking")
    # Registered session-wide in settings.json, because the frontmatter hooks of the pf-* agents
    # never fire inside built-in subagents (general-purpose, Explore). The main thread of a plain
    # session carries neither agent_id nor agent_type: the owner's own session, not guarded here.
    # Any subagent or --agent session is checked, except those with their own hook (OWN_HOOK_AGENTS).
    if not isinstance(payload, dict):
        return block("unexpected hook input; blocking")
    if "agent_id" not in payload and "agent_type" not in payload:
        return 0
    agent_type = payload.get("agent_type")
    if isinstance(agent_type, str) and agent_type in OWN_HOOK_AGENTS:
        return 0
    command = (payload.get("tool_input") or {}).get("command", "")
    if not isinstance(command, str):
        return block("unexpected hook input; blocking")
    if agent_type == CLOUD_READER and wrapper_line_ok(command):
        return 0
    if agent_type == PF_GIT:
        problem = screen(command)
        if problem:
            return block(problem)
        sys.path.append(os.path.dirname(os.path.realpath(__file__)))  # after the standard library, never before
        import git_guard  # lazy: an error here is turned into a block by guarded_main

        verdict, reason = git_guard.evaluate(command, os.environ.get("CLAUDE_PROJECT_DIR", ""), credential_problem, payload.get("permission_mode"))
        if verdict == "deny":
            return block(reason or "git write not allowed")
        if verdict == "ask":
            return ask(reason or "confirm")
        if verdict == "allow":
            return 0
    if isinstance(agent_type, str) and agent_type in OPERATOR_AGENTS:
        problem = screen(command)
        if problem:
            return block(problem)
        sys.path.append(os.path.dirname(os.path.realpath(__file__)))  # after the standard library, never before
        import operator_guard  # lazy: an error here is turned into a block by guarded_main

        verdict, reason = operator_guard.evaluate(command, os.environ.get("CLAUDE_PROJECT_DIR", ""), payload.get("permission_mode"))
        if verdict == "deny":
            return block(reason or "operator wrapper not allowed")
        if verdict == "ask":
            return ask(reason or "confirm")
    problem = check(command)
    return block(problem) if problem else 0


def guarded_main() -> int:
    """Run `main`, turning any uncaught error into a block (exit 1 would not block)."""
    try:
        return main()
    except Exception as error:  # fail closed
        return block(f"internal error, blocking: {type(error).__name__}")


if __name__ == "__main__":
    sys.exit(guarded_main())
