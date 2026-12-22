"""operator_guard.py and its dispatch in readonly_bash.py: the wrapper line, the normal-mode rule, no other command."""
import io
import json
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS))

import operator_guard as g  # noqa: E402
import pf_cloud_operate  # noqa: E402
import readonly_bash  # noqa: E402

ROOT = str(HOOKS.parent.parent.resolve())
LINE = f"python3 -I {ROOT}/.claude/hooks/pf_cloud_operate.py pause daily"


@pytest.fixture(autouse=True)
def alias_table(monkeypatch):
    monkeypatch.setattr(pf_cloud_operate, "describe", lambda alias: ("pf-daily", "us-central1"))


def run(monkeypatch, command, capsys=None, **extra):
    payload = {"tool_input": {"command": command}, "agent_type": "pf-agt-cloud-operator", **extra}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", ROOT)
    return readonly_bash.main()


def test_default_mode_asks_with_verb_alias_job_and_location(monkeypatch, capsys):
    assert run(monkeypatch, LINE, permission_mode="default") == 0
    out = json.loads(capsys.readouterr().out)["hookSpecificOutput"]
    assert out["permissionDecision"] == "ask"
    for word in ("pause", "daily", "pf-daily", "us-central1"):
        assert word in out["permissionDecisionReason"]


@pytest.mark.parametrize("mode", ["auto", "acceptEdits", "plan", "bypassPermissions", "dontAsk", "", None, 1])
def test_other_modes_deny(monkeypatch, mode):
    assert run(monkeypatch, LINE, permission_mode=mode) == 2


def test_missing_mode_denies(monkeypatch):
    assert run(monkeypatch, LINE) == 2


@pytest.mark.parametrize("command", [
    LINE + " extra", LINE + " ; ls", f"python3 {ROOT}/.claude/hooks/pf_cloud_operate.py pause daily",
    "python3 -I /elsewhere/.claude/hooks/pf_cloud_operate.py pause daily",
    f"python3 -I {ROOT}/.claude/hooks/pf_cloud_operate.py delete daily",
    f"python3 -I {ROOT}/.claude/hooks/pf_cloud_operate.py pause Daily",
    f"FOO=1 {LINE}", f"python3 -I {ROOT}/.claude/hooks/pf_cloud_operate.py pause daily --location=x",
])
def test_other_shapes_deny(monkeypatch, command):
    assert run(monkeypatch, command, permission_mode="default") == 2


@pytest.mark.parametrize("command", ["gcloud scheduler jobs pause x", "python3 --version", "touch /tmp/x", "curl http://x", "cat ~/.config/pf-agent-operator/jobs.json"])
def test_nothing_else_runs(monkeypatch, command):
    assert run(monkeypatch, command, permission_mode="default") == 2


def test_read_only_commands_still_pass(monkeypatch):
    assert run(monkeypatch, "git status", permission_mode="default") == 0


def test_unknown_alias_denies_before_asking(monkeypatch):
    def refuse(alias):
        raise pf_cloud_operate.Refused("alias not in the fixed list")
    monkeypatch.setattr(pf_cloud_operate, "describe", refuse)
    assert run(monkeypatch, LINE, permission_mode="default") == 2


@pytest.mark.parametrize("agent", ["pf-agt-cloud-auditor", "pf-agt-code-explorer", "pf-agt-git", "general-purpose"])
def test_other_agents_cannot_run_the_wrapper(monkeypatch, agent):
    payload = {"tool_input": {"command": LINE}, "agent_type": agent, "permission_mode": "default"}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", ROOT)
    assert readonly_bash.main() == 2


def test_evaluate_passes_a_foreign_line():
    assert g.evaluate("ls", ROOT, "default") == ("pass", None)


@pytest.mark.parametrize("agent", ["pf-agt-tester", "pf-agt-orchestrator", "pf-agt-coder"])
def test_more_agent_types_cannot_run_the_wrapper_through_the_read_only_hook(monkeypatch, agent):
    payload = {"tool_input": {"command": LINE}, "agent_type": agent, "permission_mode": "default"}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", ROOT)
    assert readonly_bash.main() == (0 if agent in readonly_bash.OWN_HOOK_AGENTS else 2)


def test_missing_agent_type_with_agent_id_is_blocked(monkeypatch):
    payload = {"tool_input": {"command": LINE}, "agent_id": "a1", "permission_mode": "default"}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", ROOT)
    assert readonly_bash.main() == 2


@pytest.mark.parametrize("command", [
    "rg x ~", "rg x ~/.config", "rg x /", "rg x ~/.config/gcloud", "rg x ~/.config/pf-agent-operator",
    "find ~/.config -name jobs.json", "find / -name adc.json", "grep -r x ~/.ssh",
])
def test_recursive_search_cannot_reach_home_secrets(monkeypatch, command):
    assert run(monkeypatch, command, permission_mode="default") == 2


def test_workspace_search_still_works(monkeypatch):
    assert run(monkeypatch, "rg operator .agents", permission_mode="default") == 0
