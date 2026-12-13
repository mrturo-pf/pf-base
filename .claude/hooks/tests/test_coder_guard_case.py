"""Case-insensitive command names in .claude/hooks/coder_guard.py.

The default macOS filesystem runs the real binary for `GH` or `GIT`, so the guard must
match command names without regard to case while leaving arguments untouched.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "coder_guard.py"


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "pf"
    for directory in ("modules/pf-svc-income/src", ".claude/hooks", "improvements/records"):
        (root / directory).mkdir(parents=True)
    return root


def bash(command: str, workspace: Path) -> int:
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": str(workspace / "modules/pf-svc-income"),
    }
    env = {"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(workspace)}
    result = subprocess.run(
        [sys.executable, "-I", str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, env=env
    )
    return result.returncode


@pytest.mark.parametrize(
    "command",
    [
        "GH --version",
        "Gh api user",
        "GIT push --force",
        "GIT config user.name x",
        "Git remote add o https://example.com/r.git",
        "Sudo ls",
        "GCLOUD auth list",
        "Bash -c 'gh api user'",
        "ENV gh api user",
        "Env GH api user",
        "XARGS gh api user",
        "Timeout 5 GIT push --force",
        "Make migrate",
        "ALEMBIC upgrade head",
        "Docker push img",
    ],
)
def test_capitalized_blocked_command_is_rejected(command, workspace):
    assert bash(command, workspace) == 2


@pytest.mark.parametrize(
    "command",
    [
        "git status",
        "git log --oneline -5",
        "git push origin feat/Case-Branch",
        "git diff -- src/Models.py",
        "env FOO=bar ls",
        "make test",
        "ls Docs/README.MD",
    ],
)
def test_lowercase_allowed_commands_still_pass(command, workspace):
    assert bash(command, workspace) == 0


def test_arguments_keep_their_case(workspace):
    # A capitalized branch or path is neither altered nor rejected for its case.
    assert bash("git switch Feat/Upper-Case", workspace) == 0
    assert bash("git add src/Upper/File.PY", workspace) == 0
    # The guard-file check stays case-insensitive on its own.
    assert bash("sed -i s/a/b/ ../../.CLAUDE/SETTINGS.json", workspace) == 2
