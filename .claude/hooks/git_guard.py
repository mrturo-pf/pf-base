"""Exact-shape allowlist for the git and gh write forms of the `pf-agt-git` agent (IMP-054).

`readonly_bash.main()` imports this module lazily, only for `agent_type == "pf-agt-git"`, after its
first-stage screens (expansion, multi-line input, command substitution). `evaluate` answers:

  "pass"  not a write attempt: the normal read-only rules decide (git reads stay allowed there)
  "allow" a write form that matches its shape and passed the mechanical checks (exit 0)
  "ask"   `push`, `gh pr create`, the fixed `gh issue` forms (IMP-058) and the one `gh project item-edit`
          Status form (IMP-062): the user is always prompted
  "allow" also covers the read-only `gh run list` form (IMP-054 follow-up): fixed flags, `--json` of
          a fixed field set of ids, states and times, so no commit message, run title, workflow or branch name reaches the agent
  "deny"  a write attempt that does not match, with the reason

It never answers an explicit permission "allow": exiting 0 leaves the settings `ask` rules in force.
A git or gh write must be the whole command line. Every git write takes one absolute `-C <repository
top level inside the workspace>` first. The hook itself reads the staged set (commit) and the outgoing
diff (push), and refuses guard files, credential names, workflows, git hooks, build and hook config.
It is a guard against accidents and prompt injection in a subagent, not a sandbox: same OS user, the
plain main thread is outside it, and inherited environment variables are accepted (owner, 2026-12-19).
"""
from __future__ import annotations

import os
import posixpath
import re
import shlex
import subprocess
from typing import Callable

from hook_shell import GUARD_FILES

PASS = ("pass", None)
ALLOW = ("allow", None)
SEPARATOR_TOKENS = {"|", "&&", "||", ";"}
WRITE_SUBCOMMANDS = {"add", "commit", "switch", "fetch", "pull", "push"}
# One shared pattern for `push`, `switch -c` and `gh pr create --head`: a prefix from the set, plain names.
BRANCH = re.compile(r"(?:feat|fix|docs|chore)/[a-z0-9][a-z0-9._-]*(?:/[a-z0-9][a-z0-9._-]*)*")
PUSH_REF = re.compile(r"refs/heads/(?P<b>[^:]+):refs/heads/(?P=b)")
ORIGIN_URL = re.compile(r"(?:https://github\.com/|git@github\.com:)mrturo-pf/[A-Za-z0-9][A-Za-z0-9._-]*")
GH_UNSET_ALLOWED = {
    "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY",
    "http_proxy", "https_proxy", "all_proxy", "no_proxy", "SSL_CERT_FILE", "_SSL_CERT_FILE",
}
GH_REQUIRED_FLAGS = ("--repo", "--head", "--base", "--title", "--body")
GH_REPO = re.compile(r"mrturo-pf/[A-Za-z0-9][A-Za-z0-9._-]*")
HOOK_PATHS = (".githooks", "scripts/quality", "Makefile", ".pre-commit-config.yaml")
LISTED_FILES = 25
# `gh run list` (read-only, for the pre-push active-run check): `--repo` and `--json` are required; no title,
# commit message, workflow name or head branch (repository contributors control those: injection channel), `--jq`,
# `--template`, `--web` or short flag. Use `--branch` as a filter to target one branch; no field returns free text.
GH_RUN_FLAGS = ("--repo", "--json", "--branch", "--status", "--limit")
GH_RUN_FIELDS = {"databaseId", "status", "conclusion", "event", "createdAt", "updatedAt"}
GH_RUN_STATUS = {"queued", "pending", "in_progress", "waiting", "completed"}
RUN_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,99}")

# `gh issue` (IMP-058): pf-base only, one fixed shape per verb, long flags once each, one-line values without `@`.
ISSUE_REPO = "mrturo-pf/pf-base"
ISSUE_LABELS = {"improvement", "coordination", "probe", "bug", "documentation", "enhancement"}
ISSUE_NUMBER = re.compile(r"[1-9][0-9]{0,6}")
ISSUE_TEXT_MAX = {"--title": 256, "--body": 2000, "--comment": 2000, "--milestone": 256}
ISSUE_ENUMS = {
    ("close", "--reason"): {"completed", "not planned"},
    ("lock", "--reason"): {"off_topic", "resolved", "spam", "too_heated"},
}
# verb -> (takes a number, allowed flags, required flags); `edit` also needs at least one flag besides `--repo`.
ISSUE_VERBS = {
    "create": (False, {"--title", "--body", "--label", "--milestone"}, {"--title", "--body"}),
    "edit": (True, {"--title", "--body", "--add-label", "--remove-label", "--milestone", "--remove-milestone"}, set()),
    "comment": (True, {"--body"}, {"--body"}),
    "close": (True, {"--reason", "--comment"}, set()),
    "reopen": (True, {"--comment"}, set()),
    "pin": (True, set(), set()),
    "unpin": (True, set(), set()),
    "lock": (True, {"--reason"}, set()),
    "unlock": (True, set(), set()),
}
# `gh project item-edit` (IMP-062): sets the Status of one item, selected by issue URL, to a name from a fixed list.
PROJECT_STATUS_OPTIONS = ("Planned", "Investigating", "Designed", "Approved", "In Progress", "Blocked", "Validated", "Released", "Superseded", "Closed")
PROJECT_FLAGS = ("--owner", "--url", "--field", "--value")
PROJECT_ADD_FLAGS = ("--owner", "--url")
PROJECT_RANK_FLAGS = ("--owner", "--url", "--field", "--number")
PROJECT_RANK_FIELD = "Queue rank"
PROJECT_RANK = re.compile(r"[1-9][0-9]{0,2}")  # IMP-065: 1 to 999
PROJECT_BASE_URL = re.compile(r"https://github\.com/mrturo-pf/pf-base/issues/[1-9][0-9]{0,6}")
PROJECT_ISSUE_URL = re.compile(r"https://github\.com/mrturo-pf/(?P<repo>[A-Za-z0-9._-]+)/issues/[1-9][0-9]{0,6}")
ISSUE_LABEL_FLAGS = {"--label", "--add-label", "--remove-label"}
# Read forms (IMP-062 Amendment 2, IMP-065 Amendment 2), pf-base and the Project only. No title or body for `gh issue` (contributors control them), as in gh run list; `gh project item-list` cannot be filtered and returns item text (accepted residual, hardening-status item 17(d)).
ISSUE_READ_FIELDS = {"number", "state", "labels", "milestone", "projectItems", "createdAt", "updatedAt", "closedAt"}
ISSUE_STATES = {"open", "closed", "all"}
PROJECT_LIST_FORMATS = {"json"}
API_PROTECTION = re.compile(r"repos/mrturo-pf/[A-Za-z0-9][A-Za-z0-9._-]*/branches/main/protection(?:/required_status_checks)?")

CredentialCheck = Callable[[str, list[str]], "str | None"]


def deny(reason: str) -> tuple[str, str]:
    return ("deny", reason)


def branch_ok(name: str) -> bool:
    return (
        bool(BRANCH.fullmatch(name)) and len(name) <= 100 and ".." not in name and not name.endswith((".lock", "."))
    )


def tokenize(command: str) -> list[str] | None:
    lexer = shlex.shlex(command, posix=True, punctuation_chars=True)
    lexer.commenters = ""  # a `#` inside a word is literal for the shell; shlex would drop the rest of the line
    lexer.whitespace_split = True
    try:
        return list(lexer)
    except ValueError:
        return None


def git_subcommand(words: list[str]) -> str:
    index = 0
    while index < len(words) and words[index].startswith("-"):
        index += 2 if words[index] in ("-C", "-c") else 1
    return words[index] if index < len(words) else ""


def is_attempt(words: list[str]) -> bool:
    if not words:
        return False
    if words[0] == "git":
        return git_subcommand(words[1:]) in WRITE_SUBCOMMANDS
    return words[0] == "gh" and (words[1:3] in (["pr", "create"], ["run", "list"]) or words[1:2] in (["issue"], ["project"], ["api"]))


def run_git(repo: str, *args: str) -> tuple[int, str]:
    """Run git read-only for the checks, with no inherited GIT_* variables and no fsmonitor program."""
    env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    env["GIT_NO_REPLACE_OBJECTS"] = "1"  # refs/replace cannot hide a commit from the outgoing check
    try:
        done = subprocess.run(
            ["git", "-c", "core.fsmonitor=false", "-C", repo, *args],
            capture_output=True, text=True, timeout=20, env=env, check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return 1, ""
    return done.returncode, done.stdout


def guard_path(name: str, repo: str, root: str) -> bool:
    """A guard or agent-config path: published only with the owner's confirmation in a normal-mode session."""
    low = posixpath.normpath(name).casefold()
    workspace_relative = os.path.relpath(os.path.join(repo, low), os.path.realpath(root)).replace("\\", "/")
    return bool(GUARD_FILES.match(workspace_relative)) or low.split("/")[0] in (".claude", ".agents")


def protected_problem(name: str, repo: str, root: str, credential_problem: CredentialCheck) -> str | None:
    """Reason a repository-relative path may never be staged or pushed by pf-agt-git, or None. Guard paths: see guard_path."""
    low = posixpath.normpath(name).casefold()
    parts = low.split("/")
    if parts[0] in (".githooks", ".github") or low.startswith("scripts/quality/"):
        return "a hook path"
    if parts[-1] in (".gitmodules", "makefile", ".pre-commit-config.yaml", ".gitattributes") or parts[-1].endswith(".mk"):
        return "a build, hook or submodule configuration file"
    # the credential check only reads word-shaped parts, so also test each piece of a name with spaces
    pieces = [piece for piece in re.split(r"[\s/]+", name) if piece]
    if credential_problem("git", [name]) or any(credential_problem("git", [piece]) for piece in pieces):
        return "a credential-looking name"
    return None


def names_problem(names: list[str], repo: str, root: str, credential_problem: CredentialCheck) -> str | None:
    for name in names:
        problem = protected_problem(name, repo, root, credential_problem)
        if problem:
            return f"{name} is {problem}; the owner publishes changes to it"
    return None


def hooks_problem(repo: str, root: str) -> str | None:
    """What git runs at commit, push, switch, pull and fetch, as far as `git status` can show it: committed and clean,
    here and where it is shared. Ignored code (.venv, tool configuration the hooks read) is an accepted residual."""
    code, out = run_git(repo, "config", "--get", "core.hooksPath")
    if code not in (0, 1) or out.strip() not in ("", ".githooks"):
        return "core.hooksPath must be unset or .githooks; the owner decides"
    hooks_path_set = bool(out.strip())
    code, out = run_git(repo, "status", "--porcelain", "-z", "-uall", "--", *HOOK_PATHS)
    if code or out.strip("\0"):
        return "hook-reachable paths (.githooks, scripts/quality, Makefile) are not clean; the owner decides"
    # The module hooks run ../../scripts/quality (workspace repository) and include ../pf-svc-common/make/*.mk.
    for shared, paths in ((root, ("scripts/quality",)), (os.path.join(root, "modules", "pf-svc-common"), ("make",))):
        if os.path.isdir(os.path.join(shared, paths[0])) and not os.path.exists(os.path.join(shared, ".git")):
            return f"shared hook scripts ({paths[0]}) are not in a git repository; the owner decides"
        if os.path.exists(os.path.join(shared, ".git")):
            code, out = run_git(os.path.realpath(shared), "status", "--porcelain", "-z", "-uall", "--", *paths)
            if code or out.strip("\0"):
                return f"shared hook scripts ({', '.join(paths)}) are not clean; the owner decides"
    if hooks_path_set:  # git runs only the committed .githooks, checked clean above; .git/hooks is not run
        return None
    code, out = run_git(repo, "rev-parse", "--git-path", "hooks")
    hooks = out.strip()
    if code or not hooks:
        return "cannot locate the git hooks directory"
    hooks = hooks if os.path.isabs(hooks) else os.path.join(repo, hooks)
    if os.path.isdir(hooks) and any(not name.endswith(".sample") for name in os.listdir(hooks)):
        return ".git/hooks holds a hook; the owner decides"
    return None


def remote_problem(repo: str) -> str | None:
    code, out = run_git(repo, "remote")
    if code or out.split() != ["origin"]:
        return "the repository must have exactly one remote, origin"
    code, out = run_git(repo, "config", "--get-all", "remote.origin.url")
    urls = [line for line in out.splitlines() if line]
    if code or len(urls) != 1 or not ORIGIN_URL.fullmatch(urls[0].removesuffix(".git")):
        return "remote origin must be one github.com/mrturo-pf repository"
    for query in (("--get-all", "remote.origin.pushurl"), ("--get-all", "remote.origin.push"),
                  ("--get-regexp", r"^url\..*\.(insteadof|pushinsteadof)$")):
        code, out = run_git(repo, "config", *query)
        if code not in (0, 1) or out.strip():
            return "push mappings (pushurl, push, insteadOf) are configured; the owner decides"
    return None


def split_repo(rest: list[str], root: str) -> tuple[str, str, list[str]] | str:
    if len(rest) < 3 or rest[0] != "-C" or not os.path.isabs(rest[1]):
        return "git writes need `-C <absolute repository path>` right after git"
    real, real_root = os.path.realpath(rest[1]), os.path.realpath(root)
    if not (real == real_root or real.startswith(real_root + os.sep)):
        return "git -C must name a repository inside the workspace"
    if not os.path.exists(os.path.join(real, ".git")):
        return "git -C must name the top level of a repository"
    return real, rest[2], rest[3:]


def guard_detail(repo: str, name: str, blob: str, stat: list[str]) -> str:
    """` [blob <10 hex> +added/-removed]` for one guard path, so the owner confirms content and not only a name.
    blob: a git object spec for the file (`:<path>` index, `<ref>:<path>`; "" = working tree); stat: `git diff` arguments."""
    code, out = run_git(repo, "hash-object", "--", name) if not blob else run_git(repo, "rev-parse", "--verify", "-q", blob)
    ident = out.strip()[:10] if code == 0 and out.strip() else "absent"
    code, out = run_git(repo, "diff", "--numstat", "--no-ext-diff", "--no-renames", *stat, "--", f":(literal){name}")
    cols = out.split() if code == 0 else []
    return f" [blob {ident} +{cols[0]}/-{cols[1]}]" if len(cols) >= 2 else f" [blob {ident}]"


def guard_gate(names: list[str], repo: str, root: str, mode: object, action: str,
               detail: "Callable[[str], str] | None" = None) -> tuple[str, str | None]:
    """ALLOW when no name is a guard path; otherwise ask in a normal-mode session (the prompt lists them, with a content
    fingerprint per path when `detail` is given), deny elsewhere."""
    by_shown = {printable(n): n for n in names if guard_path(n, repo, root)}  # shown name -> the real name git must see
    guarded = sorted(by_shown)
    if not guarded:
        return ALLOW
    if mode != "default":
        return deny(f"{', '.join(guarded[:5])} is a guard, agent-config or workflow path; it is published only in a normal (default) permission mode session, with the owner confirming")
    more = " ..." if len(guarded) > LISTED_FILES else ""
    shown = ", ".join(n + (detail(by_shown[n]) if detail else "") for n in guarded[:LISTED_FILES])
    return ("ask", f"pf-agt-git wants to {action} guard, agent-config or workflow paths: {shown}{more}; confirm only if you quoted these files and this content")


def with_link_targets(names: list[str], repo: str) -> list[str]:
    """The names plus, for each one that resolves elsewhere in the repository (a symlink), the resolved repository-relative path."""
    out = list(names)
    for name in names:
        resolved = os.path.relpath(os.path.realpath(os.path.join(repo, name)), repo).replace("\\", "/")
        if resolved != posixpath.normpath(name) and not resolved.startswith("../"):
            out.append(resolved)
    return out


def check_add(repo: str, args: list[str], root: str, cp: CredentialCheck, mode: object = None) -> tuple[str, str | None]:
    if len(args) < 2 or args[0] != "--":
        return deny("add takes `--` and then explicit file paths")
    names = args[1:]
    for name in names:
        if not name or name.startswith((":", "-", "~", "/")) or set("*?[") & set(name) or ".." in name.split("/"):
            return deny(f"add path not allowed: {name}")
        full = os.path.join(repo, name)
        if os.path.isdir(full):
            return deny(f"add names files, not a directory: {name}")
        if not os.path.realpath(full).startswith(repo + os.sep):
            return deny(f"add path leaves the repository: {name}")
    names = with_link_targets(names, repo)  # a symlink to .github/ must be judged as .github/
    problem = names_problem(names, repo, root, cp)
    return deny(problem) if problem else guard_gate(names, repo, root, mode, "stage", lambda n: guard_detail(repo, n, "", ["HEAD"]))


def check_commit(repo: str, args: list[str], root: str, cp: CredentialCheck, mode: object = None) -> tuple[str, str | None]:
    if not args or len(args) % 2 or any(args[i] != "-m" for i in range(0, len(args), 2)):
        return deny("commit takes only `-m <single-line message>` pairs")
    for message in args[1::2]:
        if not message.strip() or "\n" in message or "\r" in message:
            return deny("each commit message must be a non-empty single line")
    problem = hooks_problem(repo, root)
    if problem:
        return deny(problem)
    code, out = run_git(repo, "diff", "--cached", "--name-only", "-z", "--no-ext-diff", "--no-renames")
    names = [name for name in out.split("\0") if name]
    if code:
        return deny("cannot read the staged set")
    if not names:
        return deny("nothing is staged")
    names = with_link_targets(names, repo)
    problem = names_problem(names, repo, root, cp)
    return deny(problem) if problem else guard_gate(names, repo, root, mode, "commit", lambda n: guard_detail(repo, n, f":{n}", ["--cached"]))


def printable(text: str) -> str:
    """A name in a prompt: control characters and line breaks cannot forge a line."""
    return "".join(char if char.isprintable() else "?" for char in text)


def check_push(repo: str, args: list[str], root: str, cp: CredentialCheck, mode: object = None) -> tuple[str, str | None]:
    if args[:1] == ["-u"]:
        args = args[1:]
    match = PUSH_REF.fullmatch(args[1]) if len(args) == 2 and args[0] == "origin" else None
    if not match or not branch_ok(match.group("b")):
        return deny("push takes `[-u] origin refs/heads/<b>:refs/heads/<b>`, <b> = feat/, fix/, docs/ or chore/ plus a plain name")
    branch = match.group("b")
    problem = remote_problem(repo) or hooks_problem(repo, root)
    if problem:
        return deny(problem)
    outgoing = f"refs/remotes/origin/main..refs/heads/{branch}"
    # Every path of every outgoing commit, not the net diff: a file added and deleted later is still published.
    code, out = run_git(repo, "log", "--no-renames", "--no-show-signature", "--name-only", "-m", "--format=", "-z", outgoing, "--")
    if code:
        return deny("cannot compute the outgoing commits (do origin/main and the branch exist? fetch first)")
    names = sorted({name for name in out.split("\0") if name.strip("\n")})
    problem = names_problem([name.strip("\n") for name in names], repo, root, cp)
    if problem:
        return deny(problem)
    if mode != "default" and any(guard_path(name.strip("\n"), repo, root) for name in names):
        return guard_gate([name.strip("\n") for name in names], repo, root, mode, "push")
    _, count = run_git(repo, "rev-list", "--count", outgoing, "--")
    clean = [name.strip("\n") for name in names]
    guard_names = [name for name in clean if guard_path(name, repo, root)]
    others = [name for name in clean if name not in guard_names]
    # Guard paths first, each with a content fingerprint, so the 25-name cut never hides one.
    shown = [printable(name) + guard_detail(repo, name, f"refs/heads/{branch}:{name}", [f"refs/remotes/origin/main...refs/heads/{branch}"]) for name in guard_names[:LISTED_FILES]]
    shown = shown[:LISTED_FILES] + [printable(name) for name in others][:max(LISTED_FILES - len(shown), 0)]
    listed = ", ".join(shown) + (" ..." if len(names) > len(shown) else "")
    guarded = " INCLUDING GUARD PATHS" if guard_names else ""
    return ("ask", f"pf-agt-git wants to push {branch} ({count.strip() or '?'} commits, {len(names)} files{guarded}: {listed}); confirm the user commanded it")


def check_git(words: list[str], root: str, cp: CredentialCheck, mode: object = None) -> tuple[str, str | None]:
    if not root:
        return deny("CLAUDE_PROJECT_DIR is not set; blocking")
    parsed = split_repo(words[1:], root)
    if isinstance(parsed, str):
        return deny(parsed)
    repo, subcommand, args = parsed
    if subcommand == "add":
        return check_add(repo, args, root, cp, mode)
    if subcommand == "commit":
        return check_commit(repo, args, root, cp, mode)
    if subcommand == "push":
        return check_push(repo, args, root, cp, mode)
    if subcommand in ("fetch", "pull", "switch"):  # post-checkout, post-merge and reference-transaction hooks fire
        problem = (remote_problem(repo) if subcommand != "switch" else None) or hooks_problem(repo, root)
        if problem:
            return deny(problem)
    if subcommand == "fetch":
        return ALLOW if args in ([], ["origin"]) else deny("fetch takes no arguments or `origin`")
    if subcommand == "switch":
        if (len(args) == 2 and args[0] == "-c" and branch_ok(args[1])) or (
            len(args) == 1 and (args[0] == "main" or branch_ok(args[0]))
        ):
            return ALLOW
        return deny("switch takes `-c <branch>` or an existing `<branch>` or `main`, branch = feat/, fix/, docs/ or chore/ plus a plain name")
    if subcommand == "pull":
        if args not in (["--ff-only"], ["--ff-only", "origin", "main"]):
            return deny("pull takes only `--ff-only` or `--ff-only origin main`")
        code, out = run_git(repo, "status", "--porcelain", "-z", "-uno")
        if code or out.strip("\0"):
            return deny("pull needs a clean tree (no tracked changes)")
        return ALLOW
    return deny(f"git subcommand not allowed for writes: {subcommand}")


def gh_flag_problem(args: list[str]) -> tuple[str | None, dict[str, str]]:
    seen: dict[str, str] = {}
    index = 0
    while index < len(args):
        word = args[index]
        index += 1
        if not word.startswith("--") or word == "--":
            return (f"gh pr create accepts only long flags, not: {word}", seen)
        name, has_value, value = word.partition("=")
        if name in seen:
            return (f"gh pr create flag repeated: {name}", seen)
        if name == "--draft":
            if has_value:
                return ("gh pr create --draft takes no value", seen)
            seen[name] = ""
            continue
        if name not in GH_REQUIRED_FLAGS:
            return (f"gh pr create flag not allowed: {name}", seen)
        if not has_value:
            if index >= len(args):
                return (f"gh pr create flag without a value: {name}", seen)
            value = args[index]  # a value may start with `--`: it is the literal value
            index += 1
        seen[name] = value
    missing = [flag for flag in GH_REQUIRED_FLAGS if flag not in seen]
    if missing:
        return (f"gh pr create requires {', '.join(missing)}", seen)
    if not GH_REPO.fullmatch(seen["--repo"]):
        return ("gh pr create --repo must be mrturo-pf/<repository>", seen)
    if not branch_ok(seen["--head"]):
        return ("gh pr create --head must match the branch pattern (feat/, fix/, docs/ or chore/ plus a plain name), never main", seen)
    if seen["--base"] != "main":
        return ("gh pr create --base must be main", seen)
    for flag in ("--title", "--body"):
        text = seen[flag]
        if not text.strip() or "\n" in text or "\r" in text:
            return (f"gh pr create {flag} must be a non-empty single line", seen)
        if "@" in text:
            return (f"gh pr create {flag} may not contain @ (it notifies a real person)", seen)
    return None, seen


def gh_run_problem(args: list[str]) -> str | None:
    seen: dict[str, str] = {}
    index = 0
    while index < len(args):
        word = args[index]
        index += 1
        if not word.startswith("--") or word == "--":
            return f"gh run list accepts only long flags, not: {word}"
        name, has_value, value = word.partition("=")
        if name not in GH_RUN_FLAGS:
            return f"gh run list flag not allowed: {name}"
        if name in seen:
            return f"gh run list flag repeated: {name}"
        if not has_value:
            if index >= len(args):
                return f"gh run list flag without a value: {name}"
            value = args[index]
            index += 1
        seen[name] = value
    for required in ("--repo", "--json"):
        if required not in seen:
            return f"gh run list requires {required}"
    if not GH_REPO.fullmatch(seen["--repo"]):
        return "gh run list --repo must be mrturo-pf/<repository>"
    fields = seen["--json"].split(",")
    if not set(fields) <= GH_RUN_FIELDS or "" in fields:
        return f"gh run list --json takes only: {', '.join(sorted(GH_RUN_FIELDS))}"
    if "--branch" in seen and (not RUN_BRANCH.fullmatch(seen["--branch"]) or ".." in seen["--branch"]):
        return "gh run list --branch must be a plain branch name"
    if "--status" in seen and seen["--status"] not in GH_RUN_STATUS:
        return f"gh run list --status takes only: {', '.join(sorted(GH_RUN_STATUS))}"
    if "--limit" in seen and not (re.fullmatch(r"[0-9]+", seen["--limit"]) and 1 <= int(seen["--limit"]) <= 50):
        return "gh run list --limit must be a number from 1 to 50"
    return None


def gh_issue_problem(verb: str, args: list[str]) -> tuple[str | None, str, dict[str, str]]:
    """The problem (or None), the issue number ("" for create) and the flags of a `gh issue <verb>` line."""
    label = f"gh issue {verb}"
    takes_number, allowed, required = ISSUE_VERBS[verb]
    number = ""
    if takes_number:
        if not args or not ISSUE_NUMBER.fullmatch(args[0]):
            return (f"{label} needs one bare issue number right after the verb", number, {})
        number, args = args[0], args[1:]
    seen: dict[str, str] = {}
    index = 0
    while index < len(args):
        word = args[index]
        index += 1
        if not word.startswith("--") or word == "--":
            return (f"{label} accepts only long flags, not: {word}", number, seen)
        name, has_value, value = word.partition("=")
        if name not in allowed | {"--repo"}:
            return (f"{label} flag not allowed: {name}", number, seen)
        if name in seen:
            return (f"{label} flag repeated: {name}", number, seen)
        if name == "--remove-milestone":
            if has_value:
                return (f"{label} --remove-milestone takes no value", number, seen)
            seen[name] = ""
            continue
        if not has_value:
            if index >= len(args):
                return (f"{label} flag without a value: {name}", number, seen)
            value = args[index]  # a value may start with `--`: it is the literal value
            index += 1
        seen[name] = value
    if seen.get("--repo") != ISSUE_REPO:
        return (f"{label} --repo must be exactly {ISSUE_REPO}", number, seen)
    missing = sorted(required - set(seen))
    if missing:
        return (f"{label} requires {', '.join(missing)}", number, seen)
    if verb == "edit" and len(seen) < 2:
        return (f"{label} needs at least one flag to change", number, seen)
    if "--milestone" in seen and "--remove-milestone" in seen:
        return (f"{label} cannot set and remove the milestone together", number, seen)
    for name, value in seen.items():
        if name in ISSUE_LABEL_FLAGS:
            labels = value.split(",")
            if not set(labels) <= ISSUE_LABELS:
                return (f"{label} {name} takes only: {', '.join(sorted(ISSUE_LABELS))}", number, seen)
        elif (verb, name) in ISSUE_ENUMS:
            if value not in ISSUE_ENUMS[(verb, name)]:
                return (f"{label} {name} takes only: {', '.join(sorted(ISSUE_ENUMS[(verb, name)]))}", number, seen)
        elif name in ISSUE_TEXT_MAX:
            if not value.strip() or "\n" in value or "\r" in value or len(value) > ISSUE_TEXT_MAX[name]:
                return (f"{label} {name} must be a non-empty single line of at most {ISSUE_TEXT_MAX[name]} characters", number, seen)
            # shortcut: the hook cannot see quoting, so a value that is only glob characters or starts with `~` is refused (the shell would expand it); a glob inside longer text is not caught
            if not value.isprintable() or value.startswith("~") or not value.strip("*?[]"):
                return (f"{label} {name} must be printable text that a shell cannot expand (no leading ~, no bare glob)", number, seen)
            if "@" in value:
                return (f"{label} {name} may not contain @ (it notifies a real person)", number, seen)
    return None, number, seen


def gh_read_flags(label: str, args: list[str], allowed: set[str]) -> tuple[str | None, dict[str, str]]:
    """Long `--flag value` pairs of a read form, each once, none from outside `allowed`."""
    seen: dict[str, str] = {}
    index = 0
    while index < len(args):
        name = args[index]
        index += 1
        if "=" in name:  # `--flag=value` is refused, like the writes: one spelling only
            return f"{label} flag must be `--flag value`, not `--flag=value`: {name.partition('=')[0]}", seen
        if not name.startswith("--") or name not in allowed:
            return f"{label} flag not allowed: {name}", seen
        if name in seen:
            return f"{label} flag repeated: {name}", seen
        if index >= len(args):
            return f"{label} flag without a value: {name}", seen
        seen[name] = args[index]
        index += 1
    return None, seen


def check_gh_issue_read(verb: str, words: list[str], segments: list[list[str]], separators: list[str]) -> tuple[str, str | None]:
    label = f"gh issue {verb}"
    problem = gh_prefix_problem(segments, separators, label)
    if problem:
        return deny(problem)
    args = words[3:]
    if verb == "view":
        if not args or not ISSUE_NUMBER.fullmatch(args[0]):
            return deny(f"{label} needs one bare issue number right after the verb")
        args = args[1:]
        problem, seen = gh_read_flags(label, args, {"--repo", "--json"})
    else:
        problem, seen = gh_read_flags(label, args, {"--repo", "--json", "--state", "--limit", "--label"})
    if problem:
        return deny(problem)
    if seen.get("--repo") != ISSUE_REPO or "--json" not in seen:
        return deny(f"{label} requires --repo {ISSUE_REPO} and --json")
    fields = seen["--json"].split(",")
    if "" in fields or not set(fields) <= ISSUE_READ_FIELDS:
        return deny(f"{label} --json takes only: {', '.join(sorted(ISSUE_READ_FIELDS))}")
    if "--state" in seen and seen["--state"] not in ISSUE_STATES:
        return deny(f"{label} --state takes only: {', '.join(sorted(ISSUE_STATES))}")
    if "--limit" in seen and not (re.fullmatch(r"[0-9]+", seen["--limit"]) and 1 <= int(seen["--limit"]) <= 100):
        return deny(f"{label} --limit must be a number from 1 to 100")
    if "--label" in seen and seen["--label"] not in ISSUE_LABELS:
        return deny(f"{label} --label takes only: {', '.join(sorted(ISSUE_LABELS))}")
    return ALLOW


def check_gh_project_list(words: list[str], segments: list[list[str]], separators: list[str]) -> tuple[str, str | None]:
    problem = gh_prefix_problem(segments, separators, "gh project item-list")
    if problem:
        return deny(problem)
    if len(words) < 4 or words[3] != "1":
        return deny("gh project item-list takes the project number 1 first")
    problem, seen = gh_read_flags("gh project item-list", words[4:], {"--owner", "--format", "--limit"})
    if problem:
        return deny(problem)
    if seen.get("--owner") != "mrturo-pf" or seen.get("--format") not in PROJECT_LIST_FORMATS:
        return deny("gh project item-list requires --owner mrturo-pf and --format json")
    if "--limit" in seen and not (re.fullmatch(r"[0-9]+", seen["--limit"]) and 1 <= int(seen["--limit"]) <= 200):
        return deny("gh project item-list --limit must be a number from 1 to 200")
    return ALLOW


def check_gh_api(words: list[str], segments: list[list[str]], separators: list[str]) -> tuple[str, str | None]:
    """The one `gh api` read: the branch protection (required status checks) of a mrturo-pf repository's main."""
    problem = gh_prefix_problem(segments, separators, "gh api")
    if problem:
        return deny(problem)
    if len(words) != 3 or not API_PROTECTION.fullmatch(words[2]):
        return deny("gh api takes only repos/mrturo-pf/<repository>/branches/main/protection[/required_status_checks], no flags")
    return ALLOW


def check_gh_issue(segments: list[list[str]], separators: list[str]) -> tuple[str, str | None]:
    words = segments[-1]
    verb = words[2] if len(words) > 2 else ""
    if verb in ("view", "list"):
        return check_gh_issue_read(verb, words, segments, separators)
    if verb not in ISSUE_VERBS:
        return deny(f"gh issue verb not allowed: {verb or '(none)'}")
    problem = gh_prefix_problem(segments, separators, f"gh issue {verb}")
    if problem:
        return deny(problem)
    problem, number, seen = gh_issue_problem(verb, words[3:])
    if problem:
        return deny(problem)
    shown = "; ".join(f"{name} {printable(value)!r}" for name, value in seen.items() if name != "--repo")
    target = f"issue #{number}" if number else "a new issue"
    return ("ask", f"pf-agt-git wants to {verb} {target} in {ISSUE_REPO}: {shown or 'no other flags'}; confirm the user commanded it")


def gh_project_problem(verb: str, args: list[str]) -> tuple[str | None, dict[str, str]]:
    """The problem (or None) and the flags of one of the three `gh project` forms: item-edit Status, item-edit Queue rank, item-add."""
    label = f"gh project {verb}"
    if not args or args[0] != "1":
        return (f"{label} takes the project number 1 first", {})
    rest = args[1:]
    allowed = PROJECT_ADD_FLAGS if verb == "item-add" else PROJECT_FLAGS + ("--number",)
    seen: dict[str, str] = {}
    for index in range(0, len(rest), 2):
        name = rest[index]
        if name not in allowed:
            return (f"{label} flag not allowed: {name}", seen)
        if name in seen:
            return (f"{label} flag repeated: {name}", seen)
        if index + 1 >= len(rest):
            return (f"{label} flag without a value: {name}", seen)
        seen[name] = rest[index + 1]
    if verb == "item-add":
        required = PROJECT_ADD_FLAGS
    elif "--number" in seen:
        required = PROJECT_RANK_FLAGS
    else:
        required = PROJECT_FLAGS
    missing = [flag for flag in required if flag not in seen]
    if missing:
        return (f"{label} requires {', '.join(missing)}", seen)
    if set(seen) - set(required):
        return (f"{label} flag not allowed with this form: {', '.join(sorted(set(seen) - set(required)))}", seen)
    if seen["--owner"] != "mrturo-pf":
        return (f"{label} --owner must be exactly mrturo-pf", seen)
    if verb == "item-add" or "--number" in seen:  # IMP-065: the new forms are pf-base only
        if not PROJECT_BASE_URL.fullmatch(seen["--url"]):
            return (f"{label} --url must be https://github.com/mrturo-pf/pf-base/issues/<number>", seen)
        if verb == "item-edit":
            if seen["--field"] != PROJECT_RANK_FIELD:
                return (f"{label} --number takes only --field {PROJECT_RANK_FIELD!r}", seen)
            if not PROJECT_RANK.fullmatch(seen["--number"]):
                return (f"{label} --number must be a plain integer from 1 to 999", seen)
        return None, seen
    if seen["--field"] != "Status":
        return (f"{label} --field must be exactly Status", seen)
    if seen["--value"] not in PROJECT_STATUS_OPTIONS:
        return (f"{label} --value takes only: {', '.join(PROJECT_STATUS_OPTIONS)}", seen)
    match = PROJECT_ISSUE_URL.fullmatch(seen["--url"])
    repo = match["repo"] if match else ""
    if not match or repo in (".", "..") or repo[0] in "-." or repo.endswith(".git"):
        return (f"{label} --url must be https://github.com/mrturo-pf/<repository>/issues/<number>", seen)
    return None, seen


def check_gh_project(segments: list[list[str]], separators: list[str]) -> tuple[str, str | None]:
    words = segments[-1]
    verb = words[2] if len(words) > 2 else ""
    if verb == "item-list":
        return check_gh_project_list(words, segments, separators)
    if verb not in ("item-edit", "item-add"):
        return deny(f"gh project verb not allowed: {verb or '(none)'}")
    problem = gh_prefix_problem(segments, separators, f"gh project {verb}")
    if problem:
        return deny(problem)
    problem, seen = gh_project_problem(verb, words[3:])
    if problem:
        return deny(problem)
    url = printable(seen["--url"])
    if verb == "item-add":
        return ("ask", f"pf-agt-git wants to add {url} to project 1 of mrturo-pf; confirm the user commanded it")
    if "--number" in seen:
        return ("ask", f"pf-agt-git wants to set Queue rank to {seen['--number']} for {url} in project 1 of mrturo-pf; confirm the user commanded it")
    return ("ask", f"pf-agt-git wants to set the Status of {url} to {seen['--value']!r} in project 1 of mrturo-pf; confirm the user commanded it")


def gh_prefix_problem(segments: list[list[str]], separators: list[str], label: str) -> str | None:
    if len(segments) == 2:
        first = segments[0]
        if separators != ["&&"] or first[0] != "unset" or len(first) < 2 or not set(first[1:]) <= GH_UNSET_ALLOWED:
            return f"only `unset` of the proxy and CA variables may precede {label}"
    elif separators:
        return f"{label} must be the whole command"
    return None


def check_gh_run(segments: list[list[str]], separators: list[str]) -> tuple[str, str | None]:
    problem = gh_prefix_problem(segments, separators, "gh run list") or gh_run_problem(segments[-1][3:])
    return deny(problem) if problem else ALLOW


def check_gh(segments: list[list[str]], separators: list[str]) -> tuple[str, str | None]:
    problem = gh_prefix_problem(segments, separators, "gh pr create")
    if problem:
        return deny(problem)
    words = segments[-1]
    problem, seen = gh_flag_problem(words[3:])
    if problem:
        return deny(problem)
    draft = "draft" if "--draft" in seen else "NOT a draft"
    return ("ask", f"pf-agt-git wants to open a pull request ({draft}) in {seen['--repo']}: head {seen['--head']}, base main; confirm the user commanded it")


def evaluate(command: str, root: str, credential_problem: CredentialCheck, permission_mode: object = None) -> tuple[str, str | None]:
    tokens = tokenize(command)
    if tokens is None:
        return PASS
    segments: list[list[str]] = []
    separators: list[str] = []
    current: list[str] = []
    operators: list[str] = []
    for token in tokens:
        if token in SEPARATOR_TOKENS:
            if current:
                segments.append(current)
            current = []
            separators.append(token)
        elif token and all(char in "();<>|&" for char in token):
            operators.append(token)
        else:
            current.append(token)
    if current:
        segments.append(current)
    if not any(is_attempt(words) for words in segments):
        return PASS
    if operators:
        return deny("a git or gh write may not use redirections or other shell operators")
    if segments[-1][:3] == ["gh", "pr", "create"]:
        return check_gh(segments, separators)
    if segments[-1][:3] == ["gh", "run", "list"]:
        return check_gh_run(segments, separators)
    if segments[-1][:2] == ["gh", "issue"]:
        return check_gh_issue(segments, separators)
    if segments[-1][:2] == ["gh", "project"]:
        return check_gh_project(segments, separators)
    if segments[-1][:2] == ["gh", "api"]:
        return check_gh_api(segments[-1], segments, separators)
    if len(segments) != 1 or separators:
        return deny("a git write must be the whole command line")
    return check_git(segments[0], root, credential_problem, permission_mode)
