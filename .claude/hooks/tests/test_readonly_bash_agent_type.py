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


@pytest.mark.parametrize("agent", ["pf-agt-coder", "pf-agt-tester"])
def test_other_subagent_is_allowed(monkeypatch, agent):
    assert run(monkeypatch, "python3 --version", agent_type=agent) == 0


@pytest.mark.parametrize("agent", ["general-purpose", "Explore", "pf-unknown", "pf-agt-coder-2", "PF-AGT-CODER"])
def test_built_in_and_unknown_agent_is_checked(monkeypatch, agent):
    assert run(monkeypatch, "python3 --version", agent_type=agent) == 2
    assert run(monkeypatch, "git status", agent_type=agent) == 0


@pytest.mark.parametrize(
    "agent", ["pf-agt-code-explorer", "pf-agt-diff-reviewer", "pf-agt-sec-reviewer", "pf-agt-architect", "pf-agt-finance-reviewer"]
)
def test_read_only_agent_is_blocked(monkeypatch, agent):
    assert run(monkeypatch, "python3 --version", agent_type=agent) == 2


def test_orchestrator_git_write_is_blocked(monkeypatch):
    assert run(monkeypatch, "git -C . commit -m x", agent_type="pf-agt-orchestrator") == 2


def test_plain_main_thread_is_not_guarded(monkeypatch):
    assert run(monkeypatch, "python3 --version") == 0


def test_subagent_without_type_is_blocked(monkeypatch):
    assert run(monkeypatch, "python3 --version", agent_id="a1") == 2


@pytest.mark.parametrize("agent", [5, None, "", ["pf-agt-coder"]])
def test_invalid_agent_type_is_blocked(monkeypatch, agent):
    assert run(monkeypatch, "python3 --version", agent_type=agent) == 2


def wrapper_line(*words):
    root = str(HOOKS.parent.parent.resolve())
    return "python3 -I " + root + "/.claude/hooks/pf_cloud_read.py " + " ".join(words)


def test_cloud_reader_may_run_only_the_wrapper_line(monkeypatch):
    assert run(monkeypatch, wrapper_line("run-services-list", "--region=us-central1"), agent_type="pf-agt-cloud-auditor") == 0
    assert run(monkeypatch, "git status", agent_type="pf-agt-cloud-auditor") == 0


@pytest.mark.parametrize("line", [
    "python3 -I /elsewhere/pf_cloud_read.py run-services-list",
    "python3 /x/.claude/hooks/pf_cloud_read.py run-services-list",
    "python3 --version",
    "gcloud run services list",
])
def test_cloud_reader_cannot_run_anything_else(monkeypatch, line):
    assert run(monkeypatch, line, agent_type="pf-agt-cloud-auditor") == 2


@pytest.mark.parametrize("suffix", ["; ls", " && id", " | cat", " > /tmp/x", " $(id)", " `id`", " \"a b\"", " *", " ~"])
def test_cloud_reader_wrapper_line_rejects_shell_tricks(monkeypatch, suffix):
    assert run(monkeypatch, wrapper_line("run-services-list") + suffix, agent_type="pf-agt-cloud-auditor") == 2


@pytest.mark.parametrize("agent", ["pf-agt-code-explorer", "pf-agt-orchestrator", "general-purpose", "Explore", "pf-unknown"])
def test_other_agents_cannot_run_the_wrapper(monkeypatch, agent):
    assert run(monkeypatch, wrapper_line("run-services-list"), agent_type=agent) == 2


def test_cloud_reader_cannot_read_the_token_directory(monkeypatch):
    assert run(monkeypatch, "cat ~/.config/pf-agent-gcloud/token", agent_type="pf-agt-cloud-auditor") == 2
