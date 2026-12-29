"""Shared shell and path helpers for the PF PreToolUse hooks.

Used by `coder_guard.py` and `tester_bash.py`. `readonly_bash.py` and
`tests_only.py` stay self-contained on purpose (they are the minimal, reviewed
sandboxes of the read-only agents).

Everything here is fail-closed: a command that cannot be tokenized, or a path that
cannot be placed inside the workspace, is reported as a problem string.
"""
from __future__ import annotations

import os
import re
import shlex
from typing import NamedTuple

SEPARATOR_TOKENS = {"|", "&&", "||", ";"}
# Redirections with no effect on the filesystem, removed before tokenizing.
HARMLESS_REDIRECTIONS = re.compile(r"(?<!\S)(?:\d?>>?|&>)\s*(?:/dev/null|&\d)(?=\s|$|[;|&])")
REDIRECT_TOKEN = re.compile(r"^(?:<&|>&|>>|>\||&>>?|<|>)$")
ENV_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
# Environment variables that make a harmless command run something else.
DANGEROUS_ENV = re.compile(
    r"^(PATH|LD_[A-Z_]*|DYLD_[A-Z_]*|PYTHON[A-Z_]*|NODE_OPTIONS|BASH_ENV|ENV|SHELL|IFS|GIT_[A-Z_]*)="
)
DATABASE_URL_ENV = re.compile(r"^([A-Z0-9_]*DATABASE_URL)=(.*)$")
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}

# The guard, the helpers it imports, its tests, the settings that register it, and the adapters whose
# frontmatter attaches it: editing any of them would let an agent lift its own limits. The whole `hooks/` and
# `agents/` trees count, packages and tests included: python puts the script's folder first on sys.path, so a
# new `hooks/json.py` or `hooks/json/__init__.py` would replace the standard library module for the next hook. Defined here so that
# `coder_guard.py` and `git_guard.py` read one definition and cannot drift apart.
GUARD_FILES = re.compile(
    r"^(?:\.claude/(?:settings[^/]*\.json|agents/.+|hooks/.+)"
    r"|\.agents/roles/pf-agt-(?:git|cloud-operator|cloud-auditor|recorder)\.md|scripts/sync-agents\.py)\Z",
    re.S,
)
# Directories that contain those files: a file-writing command on one could delete or replace them.
GUARD_DIRS = {".claude", ".claude/agents", ".claude/hooks", ".claude/hooks/tests", ".agents/roles", "scripts"}

# Values that do not name a command: the options a wrapper skips before its command.
WRAPPER_VALUE_OPTIONS = {
    "env": {"-u", "-C", "--unset", "--chdir"},
    "command": set(),
    "builtin": set(),
    "exec": {"-a"},
    "time": {"-f", "-o"},
    "nohup": set(),
    "nice": {"-n"},
    "stdbuf": {"-i", "-o", "-e"},
    "xargs": {"-I", "-n", "-P", "-L", "-d", "-E", "-s", "-a", "-l", "-i"},
    "timeout": {"-s", "-k", "--signal", "--kill-after"},
    "npx": {"-p", "--package", "-c"},
    "uvx": {"--from", "--with", "-p", "--python"},
}
UV_RUN_VALUE_OPTIONS = {
    "--project", "--directory", "--group", "--with", "--with-requirements", "--python",
    "-p", "--extra", "--env-file", "--package", "-w", "--only-group", "--no-group",
}
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
# Marker in `Unwrapped.nested`: the command hides what it runs (env -S, a shell on stdin).
UNSUPPORTED = "\x00"


class Segment(NamedTuple):
    """One simple command: its words and the targets of its redirections."""

    words: list[str]
    write_targets: list[str]
    read_targets: list[str]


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


def split_segments(command: str, allow_redirects: bool) -> tuple[list[Segment], str | None]:
    """Tokenize `command` into simple commands joined by `|`, `&&`, `||`, `;`."""
    if "\n" in command or "\r" in command:
        return [], "multi-line commands are not allowed"
    if "`" in command or "$(" in command or "<(" in command or ">(" in command:
        return [], "command substitution is not allowed"
    problem = expansion_problem(command)
    if problem:
        return [], problem
    command = HARMLESS_REDIRECTIONS.sub(" ", command)
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.commenters = ""  # a `#` inside a word is literal for the shell; shlex would drop the rest of the line
    lexer.whitespace_split = True
    try:
        tokens = list(lexer)
    except ValueError:
        return [], f"unparseable command: {command!r}"
    segments: list[Segment] = []
    words: list[str] = []
    writes: list[str] = []
    reads: list[str] = []
    pending: str | None = None  # "w" or "r" when the next token is a redirect target
    for token in tokens + [";"]:
        if pending is not None:
            if token in SEPARATOR_TOKENS or all(c in "();<>|&" for c in token):
                return [], "redirection without a target"
            (writes if pending == "w" else reads).append(token)
            pending = None
            continue
        if token in SEPARATOR_TOKENS:
            if words:
                segments.append(Segment(words, writes, reads))
            elif writes or reads:
                return [], "redirection without a command"
            words, writes, reads = [], [], []
        elif token and all(c in "();<>|&" for c in token):
            if token == "&":
                return [], "background operator & is not allowed"
            if not (allow_redirects and REDIRECT_TOKEN.match(token)):
                return [], f"shell operator not allowed: {token}"
            pending = "w" if ">" in token else "r"
        else:
            words.append(token)
    return segments, None


def basename(word: str) -> str:
    return os.path.basename(word)


def skip_options(rest: list[str], value_options: set[str]) -> list[str]:
    index = 0
    while index < len(rest):
        word = rest[index]
        if word == "--":
            index += 1
            break
        if word.startswith("-") and word != "-":
            index += 2 if word in value_options else 1
            continue
        break
    return rest[index:]


def short_cluster_has(word: str, letters: str) -> bool:
    return (
        word.startswith("-")
        and not word.startswith("--")
        and any(letter in word[1:] for letter in letters)
    )


class Unwrapped(NamedTuple):
    env: list[str]  # leading NAME=value assignments, all wrapper layers
    words: list[str]  # the command that really runs (empty if only nested remains)
    nested: list[str]  # command lines that run inside it (sh -c, eval, find -exec)


def unwrap(words: list[str]) -> Unwrapped:
    """Strip env assignments and wrapper commands to find the command that runs."""
    env: list[str] = []
    nested: list[str] = []
    for _ in range(8):
        index = 0
        while index < len(words) and ENV_ASSIGNMENT.match(words[index]):
            env.append(words[index])
            index += 1
        words = words[index:]
        if not words:
            break
        # Lowercase only the command word: `ENV`, `Bash`, `Xargs` run the real binary on a
        # case-insensitive filesystem (the default on macOS). Arguments keep their case.
        name, rest = basename(words[0]).lower(), words[1:]
        if name == "env" and any(
            short_cluster_has(w, "SC") or w.startswith(("--split", "--chdir")) for w in rest
        ):
            return Unwrapped(env, [], [UNSUPPORTED])
        if name in WRAPPER_VALUE_OPTIONS:
            rest = skip_options(rest, WRAPPER_VALUE_OPTIONS[name])
            if name == "timeout" and rest:
                rest = rest[1:]  # the duration
            words = rest
        elif name == "uv" and rest[:1] == ["run"]:
            words = skip_options(rest[1:], UV_RUN_VALUE_OPTIONS)
        elif name == "uv" and rest[:2] == ["tool", "run"]:
            words = skip_options(rest[2:], UV_RUN_VALUE_OPTIONS)
        elif name in {"npm", "pnpm", "yarn"} and rest[:1] and rest[0] in {"exec", "x", "dlx"}:
            words = skip_options(rest[1:], set())
        elif name in {"poetry", "pipenv", "pipx"} and rest[:1] == ["run"]:
            words = skip_options(rest[1:], set())
        elif name in SHELLS:
            return _unwrap_shell(env, nested, words, rest)
        elif name == "eval":
            nested.append(" ".join(rest))
            return Unwrapped(env, [], nested)
        else:
            break
    if words and basename(words[0]).lower() == "find":
        nested.extend(_find_exec_commands(words[1:]))
    return Unwrapped(env, words, nested)


def _unwrap_shell(env: list[str], nested: list[str], words: list[str], rest: list[str]) -> Unwrapped:
    # Scan every option (`-o pipefail -c ...`): the first non-option word is a script.
    for index, word in enumerate(rest):
        if short_cluster_has(word, "c") or word == "--command":
            following = rest[index + 1:]
            if following:
                nested.append(following[0])
                return Unwrapped(env, [], nested)
            return Unwrapped(env, words, nested)
    if not any(not w.startswith("-") for w in rest):
        # A shell with no script and no -c reads its commands from stdin.
        return Unwrapped(env, [], [UNSUPPORTED])
    return Unwrapped(env, words, nested)


def _find_exec_commands(args: list[str]) -> list[str]:
    commands: list[str] = []
    index = 0
    while index < len(args):
        if args[index] in {"-exec", "-execdir", "-ok", "-okdir"}:
            end = index + 1
            while end < len(args) and args[end] not in {";", "+", "\\;"}:
                end += 1
            commands.append(shlex.join(args[index + 1:end]))
            index = end
        index += 1
    return commands


def suspicious_command_word(word: str) -> bool:
    """True when the command name is built by the shell (expansion or globbing)."""
    return any(c in word for c in "$*?[{") or word.startswith("$'")


def database_url_problem(env: list[str]) -> str | None:
    """Reject dangerous env assignments and database URLs that are not loopback."""
    for assignment in env:
        if DANGEROUS_ENV.match(assignment):
            return f"environment assignment not allowed: {assignment.split('=', 1)[0]}"
        match = DATABASE_URL_ENV.match(assignment)
        if match:
            value = match.group(2)
            if "host=" in value:
                return f"{match.group(1)} may not override its host"
            host = re.sub(r"^[a-z0-9+]+://([^@/]*@)?", "", value).split("/", 1)[0]
            host = host.rsplit(":", 1)[0] if not host.endswith("]") else host
            if host not in LOOPBACK_HOSTS:
                return f"{match.group(1)} must point at a loopback host"
    return None


def path_problem(
    path: str,
    root: str,
    base: str | None = None,
    protected: tuple[str, ...] = (),
) -> str | None:
    """Return why `path` is not editable, or None.

    The path is resolved with realpath (symlinks included) and must be inside the
    workspace `root`, outside every `protected` workspace-relative prefix and outside
    any `.git` directory.
    """
    if not root:
        return "CLAUDE_PROJECT_DIR is not set; blocking"
    expanded = os.path.expanduser(path)
    if not os.path.isabs(expanded):
        expanded = os.path.join(base or root, expanded)
    real = os.path.realpath(expanded)
    real_root = os.path.realpath(root)
    relative = os.path.relpath(real, real_root).replace("\\", "/")
    if relative == ".." or relative.startswith("../") or os.path.isabs(relative):
        return f"path is outside the workspace: {path}"
    # Case-insensitive: the default macOS filesystem treats `.Claude` as `.claude`.
    relative = relative.casefold()
    parts = relative.split("/")
    if ".git" in parts:
        return f"git internals are not editable: {path}"
    for prefix in protected:
        if relative == prefix.casefold() or relative.startswith(prefix.casefold() + "/"):
            return f"path is protected ({prefix}/): {path}"
    return None
