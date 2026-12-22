"""pf-agt-coder may not run the cloud read wrapper, nor edit it or its tests (IMP-053)."""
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
    for directory in ("modules/pf-svc-income/src", ".claude/hooks/tests"):
        (root / directory).mkdir(parents=True)
    return root


def run(tool: str, tool_input: dict, workspace: Path) -> int:
    payload = {"tool_name": tool, "tool_input": tool_input, "cwd": str(workspace)}
    env = {"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(workspace)}
    return subprocess.run(
        [sys.executable, "-I", str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, env=env
    ).returncode


@pytest.mark.parametrize("command", [
    "python3 -I .claude/hooks/pf_cloud_read.py run-services-list",
    "python3 /x/pf/.claude/hooks/pf_cloud_read.py logs-read pf",
])
def test_coder_cannot_run_the_wrapper(command, workspace):
    assert run("Bash", {"command": command}, workspace) == 2


@pytest.mark.parametrize("path", [
    ".claude/hooks/pf_cloud_read.py",
    ".claude/hooks/tests/test_pf_cloud_read.py",
    ".claude/agents/pf-agt-cloud-auditor.md",
])
def test_coder_cannot_write_the_wrapper_files(path, workspace):
    assert run("Write", {"file_path": str(workspace / path), "content": "x"}, workspace) == 2


def test_coder_can_still_run_the_wrapper_tests(workspace):
    assert run("Bash", {"command": "python3 -m pytest .claude/hooks/tests/test_pf_cloud_read.py"}, workspace) == 0


@pytest.mark.parametrize("command", [
    "python3 -I .claude/hooks/pf_cloud_operate.py pause daily",
    "python3 /x/pf/.claude/hooks/pf_cloud_operate.py run daily",
])
def test_coder_cannot_run_the_operator_wrapper(command, workspace):
    assert run("Bash", {"command": command}, workspace) == 2


@pytest.mark.parametrize("path", [
    ".claude/hooks/pf_cloud_operate.py",
    ".claude/hooks/operator_guard.py",
    ".claude/agents/pf-agt-cloud-operator.md",
    ".agents/roles/pf-agt-cloud-operator.md",
])
def test_coder_cannot_write_the_operator_files(path, workspace):
    assert run("Write", {"file_path": str(workspace / path), "content": "x"}, workspace) == 2
