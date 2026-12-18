"""readonly_bash.main lets only the agents with their own hook through and fails closed for any other type."""
import io
import json
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS))

import readonly_bash  # noqa: E402


@pytest.fixture(autouse=True)
def workspace(monkeypatch):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(HOOKS.parent.parent))


def run(monkeypatch, command, **extra):
    payload = {"tool_input": {"command": command}, **extra}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    return readonly_bash.main()


@pytest.mark.parametrize("agent", ["pf-coder", "pf-tester"])
def test_other_subagent_is_allowed(monkeypatch, agent):
    assert run(monkeypatch, "python3 --version", agent_type=agent) == 0


@pytest.mark.parametrize("agent", ["general-purpose", "Explore", "pf-unknown", "pf-coder-2", "PF-CODER"])
def test_built_in_and_unknown_agent_is_checked(monkeypatch, agent):
    assert run(monkeypatch, "python3 --version", agent_type=agent) == 2
    assert run(monkeypatch, "git status", agent_type=agent) == 0


@pytest.mark.parametrize(
    "agent", ["pf-reader", "pf-reviewer", "pf-security-reviewer", "pf-architect", "pf-domain-reviewer"]
)
def test_read_only_agent_is_blocked(monkeypatch, agent):
    assert run(monkeypatch, "python3 --version", agent_type=agent) == 2


def test_orchestrator_git_write_is_blocked(monkeypatch):
    assert run(monkeypatch, "git -C . commit -m x", agent_type="pf-orchestrator") == 2


def test_plain_main_thread_is_not_guarded(monkeypatch):
    assert run(monkeypatch, "python3 --version") == 0


def test_subagent_without_type_is_blocked(monkeypatch):
    assert run(monkeypatch, "python3 --version", agent_id="a1") == 2


@pytest.mark.parametrize("agent", [5, None, "", ["pf-coder"]])
def test_invalid_agent_type_is_blocked(monkeypatch, agent):
    assert run(monkeypatch, "python3 --version", agent_type=agent) == 2
