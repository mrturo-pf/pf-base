"""The one gh form coder_guard.py allows: `gh pr create`, behind an `ask` decision.

Allowed: exit 0 and a PreToolUse `ask` JSON on stdout. Everything else gh stays exit 2
with an empty stdout.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "coder_guard.py"
BASE = "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title 'feat: x' --body 'Adds x'"
UNSET = "unset HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY http_proxy https_proxy all_proxy no_proxy SSL_CERT_FILE _SSL_CERT_FILE"


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "pf"
    for directory in ("modules/pf-svc-income/src", ".claude/hooks", "improvements/records"):
        (root / directory).mkdir(parents=True)
    return root


def run(command: str, workspace: Path) -> subprocess.CompletedProcess:
    payload = {
        "tool_name": "Bash",
        "tool_input": {"command": command},
        "cwd": str(workspace / "modules/pf-svc-income"),
    }
    env = {"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(workspace)}
    return subprocess.run(
        [sys.executable, "-I", str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, env=env
    )


@pytest.mark.parametrize(
    "command",
    [
        BASE,
        BASE + " --draft",
        "gh pr create --draft --repo mrturo-pf/pf-base --head feat/x --base main --title t --body b",
        f"{UNSET} && {BASE}",
        "unset HTTPS_PROXY && " + BASE,
        "gh pr create --repo=mrturo-pf/pf-db --head=fix/a.b_c --base=main --title='fix: y' --body='Fixes y'",
        BASE.replace("--title 'feat: x'", "--title --web"),  # a value starting with `--` is the literal value
        "GH" + BASE[2:],  # same rules as `gh`
    ],
)
def test_allowed_form_asks_the_user(command, workspace):
    result = run(command, workspace)
    assert result.returncode == 0, result.stderr
    decision = json.loads(result.stdout)["hookSpecificOutput"]
    assert decision["hookEventName"] == "PreToolUse"
    assert decision["permissionDecision"] == "ask"
    assert decision["permissionDecisionReason"] == (
        "pf-coder wants to open a pull request; confirm the user commanded it"
    )


FLAGS = "--repo mrturo-pf/pf-base --head feat/x --base main --title t --body b"


@pytest.mark.parametrize(
    "command",
    [
        # other gh use
        "gh --version",
        "gh auth status",
        "gh api user",
        "gh pr merge 1",
        "gh pr close 1",
        "gh pr edit 1",
        "gh pr comment 1",
        "gh pr view 1",
        "gh pr list",
        "gh run list",
        "gh issue create",
        "gh repo view",
        "gh secret list",
        "gh workflow run x",
        "gh alias set a b",
        "gh extension install x",
        f"gh -R mrturo-pf/x pr create {FLAGS}",
        f"gh --hostname h pr create {FLAGS}",
        # gh not literal at the top level
        f"./gh pr create {FLAGS}",
        f"/usr/bin/gh pr create {FLAGS}",
        f"bin/gh pr create {FLAGS}",
        f"GH_HOST=x gh pr create {FLAGS}",
        f"env gh pr create {FLAGS}",
        f"command gh pr create {FLAGS}",
        f"builtin gh pr create {FLAGS}",
        f"exec gh pr create {FLAGS}",
        f"nohup gh pr create {FLAGS}",
        f"time gh pr create {FLAGS}",
        f"nice gh pr create {FLAGS}",
        f"timeout 5 gh pr create {FLAGS}",
        f"stdbuf -o0 gh pr create {FLAGS}",
        f"xargs gh pr create {FLAGS}",
        f"npx gh pr create {FLAGS}",
        f"uvx gh pr create {FLAGS}",
        f"uv run gh pr create {FLAGS}",
        f"poetry run gh pr create {FLAGS}",
        f"bash -c 'gh pr create {FLAGS}'",
        f"eval gh pr create {FLAGS}",
        f"find . -exec gh pr create {FLAGS} ;",
        # text around the command
        f"echo x | gh pr create {FLAGS}",
        f"gh pr create {FLAGS} | cat",
        f"cd modules/pf-svc-income && gh pr create {FLAGS}",
        f"export A=1 && gh pr create {FLAGS}",
        f"unset FOO && gh pr create {FLAGS}",
        f"unset HTTP_PROXY ; gh pr create {FLAGS}",
        f"unset HTTP_PROXY || gh pr create {FLAGS}",
        f"unset HTTP_PROXY && ls && gh pr create {FLAGS}",
        f"gh pr create {FLAGS} && ls",
        f"gh pr create {FLAGS} > out.txt",
        f"gh pr create {FLAGS} 2>/dev/null",
        f"gh pr create {FLAGS} $(id)",
        f"gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title \"$(id)\" --body b",
        f"gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title '`id`' --body b",
        # required flags
        "gh pr create",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title t",
        "gh pr create --head feat/x --base main --title t --body b",
        "gh pr create --repo mrturo-pf/pf-base --base main --title t --body b",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --title t --body b",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --body b",
        # flag shape
        f"gh pr create {FLAGS} --title again",
        f"gh pr create {FLAGS} --draft --draft",
        f"gh pr create {FLAGS} --draft=true",
        f"gh pr create {FLAGS} -d",
        f"gh pr create {FLAGS} -w",
        f"gh pr create -R mrturo-pf/pf-base --head feat/x --base main --title t --body b",
        f"gh pr create {FLAGS} --",
        f"gh pr create {FLAGS} -- extra",
        f"gh pr create {FLAGS} extra",
        f"gh pr create {FLAGS} --draft --web",
        f"gh pr create {FLAGS} --web",
        f"gh pr create {FLAGS} --body-file x.md",
        f"gh pr create {FLAGS} --template t",
        f"gh pr create {FLAGS} --fill",
        f"gh pr create {FLAGS} --fill-first",
        f"gh pr create {FLAGS} --assignee x",
        f"gh pr create {FLAGS} --reviewer x",
        f"gh pr create {FLAGS} --label x",
        f"gh pr create {FLAGS} --project x",
        f"gh pr create {FLAGS} --milestone x",
        f"gh pr create {FLAGS} --editor",
        f"gh pr create {FLAGS} --recover x",
        f"gh pr create {FLAGS} --no-maintainer-edit",
        f"gh pr create {FLAGS} --title",  # repeated, and no value
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --body b --title",
        # values
        "gh pr create --repo mrturo-pf/.. --head feat/x --base main --title t --body b",
        "gh pr create --repo mrturo-pf/.x --head feat/x --base main --title t --body b",
        "gh pr create --repo other/pf-base --head feat/x --base main --title t --body b",
        "gh pr create --repo pf-base --head feat/x --base main --title t --body b",
        "gh pr create --repo mrturo-pf/pf-base/x --head feat/x --base main --title t --body b",
        "gh pr create --repo mrturo-pf/pf-base --head other:feat/x --base main --title t --body b",
        "gh pr create --repo mrturo-pf/pf-base --head -x --base main --title t --body b",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base develop --title t --body b",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base Main --title t --body b",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title '' --body b",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title t --body ''",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title 'thanks @someone' --body b",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title t --body 'cc @someone'",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title 'fix .claude/hooks' --body b",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title t --body 'see improvements/records/x'",
        "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title t --body=.claude/x",
    ],
)
def test_other_gh_use_is_blocked(command, workspace):
    result = run(command, workspace)
    assert result.returncode == 2, result.stdout
    assert result.stdout == ""


def test_multiline_command_is_blocked(workspace):
    assert run(BASE + "\nls", workspace).returncode == 2
