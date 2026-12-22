"""git commit and git push are blocked for the read-only and pf-agt-tester Bash guards."""
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS))

import readonly_bash  # noqa: E402
import tester_bash  # noqa: E402

WRITES = [
    "git commit",
    "git push",
    "git -C modules/pf-db commit -m x",
    "git -C modules/pf-db push",
]
READS = ["git status", "git -C modules/pf-db log"]
GUARDS = [readonly_bash.check, tester_bash.check]


@pytest.fixture(autouse=True)
def workspace(monkeypatch):
    # `git -C <path>` is only accepted for a path inside the workspace.
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(HOOKS.parent.parent))


@pytest.mark.parametrize("guard", GUARDS)
@pytest.mark.parametrize("command", WRITES)
def test_git_write_is_rejected(guard, command):
    assert guard(command)


@pytest.mark.parametrize("guard", GUARDS)
@pytest.mark.parametrize("command", READS)
def test_git_read_is_allowed(guard, command):
    assert guard(command) is None
