"""Drift check between `.claude/settings.json` (Read deny rules) and `readonly_bash.py`.

This compares two approximations we wrote; it does NOT prove Claude Code enforces the
rules. The live acceptance matrix (docs/agents/hardening-status.md) is that proof.
A new `SECRET_NAME` alternative that is not added to CASES is not detected.
"""
import json
import re
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent
SETTINGS = HOOKS.parent / "settings.json"
sys.path.insert(0, str(HOOKS))

from readonly_bash import SECRET_DIRS, secret_argument  # noqa: E402


def load_all_rules() -> list[str]:
    # Fails (never skips) when the file is missing or invalid.
    deny = json.loads(SETTINGS.read_text())["permissions"]["deny"]
    assert deny and all(isinstance(r, str) for r in deny)
    return deny


def load_rules() -> list[str]:
    """The Read deny rules (the table below compares only these)."""
    return [r for r in load_all_rules() if r.startswith("Read(")]


def to_regex(pattern: str) -> re.Pattern:
    """Small gitignore-style translation: `*` stays in one directory, `**` crosses them."""
    out, i = "", 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out, i = out + "(?:.*/)?", i + 3
        elif pattern.startswith("/**", i):
            out, i = out + "/.*", i + 3
        elif pattern[i] == "*":
            out, i = out + "[^/]*", i + 1
        elif pattern[i] == "?":
            out, i = out + "[^/]", i + 1
        else:
            out, i = out + re.escape(pattern[i]), i + 1
    return re.compile(("" if "/" in pattern else "(?:.*/)?") + out + "$")


def read_denied(path: str, rules: list[str]) -> bool:
    """Last matching rule wins; a rule starting with `!` carves the path out."""
    denied = False
    for rule in rules:
        match = re.fullmatch(r"Read\((.*)\)", rule)
        assert match, f"not a single Read(...) rule: {rule}"
        pattern = match.group(1)
        negate = pattern.startswith("!")
        if to_regex(pattern.lstrip("!")).match(path):
            denied = not negate
    return denied


# (path, denied by the Read rules, blocked by the Bash guard). Bash is stricter on
# `secrets/` (SECRET_DIRS blocks anything under it); the Read rules carve out tracked files.
CASES = [
    (".env", True, True),
    ("modules/x/.env", True, True),
    (".env.local", True, True),
    ("a/b/prod.env", True, True),
    ("secrets/prod.env", True, True),
    (".config/pf-agent-operator/jobs.json", True, True),
    (".config/gcloud/configurations/config_pf-operator", True, True),
    (".env.example", False, False),
    (".env.sample", False, False),
    (".env.template", False, False),
    ("modules/pf-db/.env.example", False, False),
    ("secrets/README.md", False, True),
    ("secrets/.gitignore", False, True),
    ("secrets/x.example", False, True),
    ("modules/pf-db/secrets/neon.env.example", False, True),
    ("docs/x.md", False, False),
    ("modules/x/id_rsa", True, True),
    ("modules/x/id_ed25519.pub", True, True),
    ("a/server.pem", True, True),
    ("a/x.key", True, True),
    ("a/x.p12", True, True),
    ("a/x.pfx", True, True),
    ("a/x.jks", True, True),
    ("a/x.tfvars", True, True),
    ("a/x.tfstate", True, True),
    ("a/.npmrc", True, True),
    ("a/.netrc", True, True),
    ("a/.pgpass", True, True),
    ("a/.pypirc", True, True),
    ("modules/pf-sheets/.clasprc.json", True, True),
    ("a/adc.json", True, True),
    ("a/access_tokens.db", True, True),
    ("a/.ssh/config", True, True),
    ("a/.aws/config", True, True),
    ("a/.gnupg/pubring.kbx", True, True),
    ("a/.kube/config", True, True),
    ("a/.docker/config.json", True, True),
]


@pytest.mark.parametrize(("path", "read", "bash"), CASES)
def test_read_rules_match_table(path, read, bash):
    assert read_denied(path, load_rules()) is read


@pytest.mark.parametrize(("path", "read", "bash"), CASES)
def test_bash_guard_matches_table(path, read, bash):
    assert bool(secret_argument("cat", [path])) is bash


def test_every_secret_dir_has_a_deny_rule():
    rules = " ".join(load_rules())
    for directory in SECRET_DIRS:
        assert f"{directory}/" in rules, f"no Read deny rule for {directory}/"


def test_home_rules_exist():
    rules = load_rules()
    for rule in ("Read(~/.ssh/**)", "Read(~/.aws/**)", "Read(~/.config/gcloud/**)"):
        assert rule in rules


def test_each_rule_is_one_plain_entry():
    for rule in load_all_rules():
        assert re.fullmatch(r"Read\(!?[^|()]+\)|mcp__[A-Za-z0-9_]+", rule), rule


def test_neon_connector_is_denied():
    """IMP-053: the write-mode Neon MCP connectors (it connects as the database owner) stay denied."""
    rules = load_all_rules()
    for rule in ("mcp__claude_ai_Neon", "mcp__plugin_neon_neon"):
        assert rule in rules


# The matcher is itself checked on `*` versus `**` and on `!`, so a wrong translation
# cannot make the table above agree by accident.
@pytest.mark.parametrize(
    ("rules", "path", "expected"),
    [
        (["Read(*.env)"], "a/b/c.env", True),
        (["Read(**/secrets/*)"], "secrets/a", True),
        # Models `*` as one level; Claude Code also denied a nested file under secrets/ in the
        # live matrix, so this matcher is shallower than the real one (safe direction).
        (["Read(**/secrets/*)"], "secrets/a/b", False),
        (["Read(**/.ssh/**)"], "x/.ssh/a/b", True),
        (["Read(.env*)", "Read(!.env.example)"], ".env.example", False),
        (["Read(.env*)", "Read(!.env.example)"], ".env.prod", True),
        (["Read(!.env.example)", "Read(.env*)"], ".env.example", True),
    ],
)
def test_matcher_semantics(rules, path, expected):
    assert read_denied(path, rules) is expected


def test_bash_hook_is_registered_session_wide():
    hooks = json.loads(SETTINGS.read_text())["hooks"]["PreToolUse"]
    assert any(
        h["matcher"] == "Bash" and "readonly_bash.py" in x["command"] for h in hooks for x in h["hooks"]
    )


def test_session_wide_hook_runs_isolated():
    # `-I` keeps the script's folder off sys.path, so a file added next to the hook cannot shadow the standard library.
    hooks = json.loads(SETTINGS.read_text())["hooks"]["PreToolUse"]
    commands = [x["command"] for h in hooks for x in h["hooks"] if "readonly_bash.py" in x["command"]]
    assert commands and all(c.startswith("python3 -I ") for c in commands)


def test_git_commit_and_push_ask_rules_stay():
    # The main thread's only git control, and the rules that also cover `git -C <repo> commit|push` of pf-agt-git (IMP-054).
    ask = json.loads(SETTINGS.read_text())["permissions"]["ask"]
    assert {"Bash(git commit:*)", "Bash(git push:*)", "Bash(git -C * commit:*)", "Bash(git -C * push:*)"} <= set(ask)
