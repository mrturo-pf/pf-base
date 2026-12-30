"""Tests for .claude/hooks/coder_guard.py.

The hook runs as a subprocess with the JSON payload Claude Code sends, so the tests
prove the exit code the agent would see.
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
    for directory in (
        "modules/pf-svc-income/src",
        "modules/pf-svc-income/tests",
        "modules/pf-db/alembic",
        ".claude/hooks",
        ".claude/agents",
        "improvements/records/IMP-1",
        "postman",
        "docs",
    ):
        (root / directory).mkdir(parents=True)
    (root / "modules/pf-svc-income/link_to_claude").symlink_to(root / ".claude")
    (root / "modules/pf-svc-income/link_to_records").symlink_to(root / "improvements/records")
    return root


def run_guard(tool: str, tool_input: dict, root: Path | None, cwd: Path | None = None) -> int:
    payload = {"tool_name": tool, "tool_input": tool_input}
    if cwd is not None:
        payload["cwd"] = str(cwd)
    env = {"PATH": os.environ["PATH"]}
    if root is not None:
        env["CLAUDE_PROJECT_DIR"] = str(root)
    result = subprocess.run(
        [sys.executable, "-I", str(HOOK)],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        env=env,
    )
    return result.returncode


def bash(command: str, workspace: Path) -> int:
    return run_guard("Bash", {"command": command}, workspace, workspace / "modules/pf-svc-income")


# --- Edit/Write -------------------------------------------------------------


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize(
    "relative",
    [
        "modules/pf-svc-income/src/app.py",
        "modules/pf-svc-income/tests/test_app.py",
        "modules/pf-db/alembic/versions/0005_x.py",
        "postman/pf-ecosystem.postman_collection.json",
        "improvements/workflow.md",
        "docs/agents/verification-discipline.md",
        "AGENTS.md",
    ],
)
def test_edit_allows_workspace_files(workspace, tool, relative):
    assert run_guard(tool, {"file_path": str(workspace / relative)}, workspace) == 0


def test_edit_allows_relative_path_from_cwd(workspace):
    cwd = workspace / "modules/pf-svc-income"
    assert run_guard("Edit", {"file_path": "src/app.py"}, workspace, cwd) == 0


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize(
    "relative",
    [
        ".claude/agents/pf-agt-coder.md",
        ".claude/hooks/coder_guard.py",
        ".claude/hooks/readonly_bash.py",
        ".claude/hooks/hook_shell.py",
        ".claude/hooks/tester_bash.py",
        ".claude/hooks/git_guard.py",
        ".claude/hooks/tests/test_git_guard.py",
        ".claude/hooks/tests/test_agents_hook_drift.py",
        ".claude/hooks/tests/test_git_writes_blocked.py",
        ".claude/agents/pf-agt-git.md",
        ".agents/roles/pf-agt-git.md",
        ".agents/roles/pf-agt-coder.md",
        ".agents/roles/pf-agt-diff-reviewer.md",
        ".agents/roles/pf-agt-orchestrator.md",
        ".agents/roles/pf-agt-planner.md",
        ".agents/shared/domain-triggers.md",
        ".agents/shared/security-triggers.md",
        ".agents/shared/runtime-boundaries.md",
        ".agents/catalog.yaml",
        "scripts/sync-agents.py",
        ".claude/hooks/json.py",
        ".claude/hooks/json/__init__.py",
        ".claude/hooks/tests/test_hooks.py",
        ".claude/hooks/tests/conftest.py",
        ".claude/hooks/shlex.py",
        ".claude/agents/pf-agt-code-explorer.md",
        ".claude/agents/pf-agt-tester.md",
        ".claude/hooks/tests/test_coder_guard.py",
        ".claude/hooks/tests/test_coder_guard_gh.py",
        ".claude/settings.json",
        ".claude/settings.local.json",
        ".Claude/hooks/CODER_GUARD.py",
        "modules/pf-svc-income/link_to_claude/hooks/coder_guard.py",
        "modules/pf-svc-income/link_to_claude/hooks/x.py",
        "modules/pf-svc-income/src/../../../.claude/settings.json",
        "modules/pf-svc-income/.git/hooks/pre-commit",
    ],
)
def test_edit_blocks_protected_paths(workspace, tool, relative):
    assert run_guard(tool, {"file_path": str(workspace / relative)}, workspace) == 2


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize(
    "relative",
    [
        ".claude/x",
        "improvements/records/IMP-1/plan.md",
        "improvements/records/IMP-2/brief.md",
        "modules/pf-svc-income/link_to_records/IMP-1/plan.md",
        "modules/pf-svc-income/src/../../../.claude/x",
    ],
)
def test_edit_allows_claude_and_records_except_the_guard(workspace, tool, relative):
    assert run_guard(tool, {"file_path": str(workspace / relative)}, workspace) == 0


@pytest.mark.parametrize("path", ["/etc/hosts", "../gcp-scheduler-runner/job.yaml", "~/.zshrc"])
def test_edit_blocks_outside_workspace(workspace, path):
    assert run_guard("Write", {"file_path": path}, workspace) == 2


def test_edit_blocks_sibling_with_workspace_prefix(workspace, tmp_path):
    sibling = tmp_path / "pf-evil/file.py"
    assert run_guard("Write", {"file_path": str(sibling)}, workspace) == 2


def test_edit_blocks_without_project_dir(workspace):
    path = workspace / "modules/pf-svc-income/src/app.py"
    assert run_guard("Edit", {"file_path": str(path)}, None) == 2


def test_blocks_missing_file_path_and_unknown_tool(workspace):
    assert run_guard("Edit", {}, workspace) == 2
    assert run_guard("Read", {"file_path": str(workspace / "AGENTS.md")}, workspace) == 2


def test_blocks_unreadable_input():
    result = subprocess.run(
        [sys.executable, "-I", str(HOOK)], input="not json", capture_output=True, text=True
    )
    assert result.returncode == 2


# --- Bash: documented validation commands stay allowed ----------------------

DOCUMENTED_COMMANDS = [
    # pf-svc-gateway-proxy
    "uv sync --group dev",
    "uv run uvicorn pf_svc_gateway_proxy.main:app --reload --port 8080",
    "uv run ruff check src tests",
    "uv run pytest -q",
    # pf-svc-income, pf-svc-reference
    "make install",
    "make local-up",
    "make check",
    "make test",
    "make lint",
    # pf-svc-user
    "make run",
    "make lint && make dead-code && make typecheck && make test-cov",
    "PF_SVC_USER_DATABASE_URL=postgresql+asyncpg://pf_db:pf_db@localhost:5432/pf_db make test",
    # pf-svc-common
    "python3 scripts/sync_deps.py",
    "bash -n scripts/*.sh",
    "python3 -m py_compile scripts/*.py",
    "python3 -m unittest discover -s scripts/tests",
    "python3 scripts/check_docs.py --root .",
    # pf-sheets
    "npm install",
    "npx jest",
    "npx eslint src tests",
    "npm run lint",
    "npm run test:coverage",
    # pf-db
    "make local-up-test",
    "make migration-check",
    "alembic current",
    "alembic revision -m add_table",
    # postman
    "jq empty pf-ecosystem.postman_collection.json",
    "jq empty pf-ecosystem.postman_environment.local.json",
    "jq empty pf-ecosystem.postman_environment.gcp.json",
    "git diff --check",
    # improvements
    "python3 scripts/validate-improvements.py --write-generated",
    "python3 scripts/validate-improvements.py",
    # Everyday work
    "make -C ../pf-db check",
    "env FOO=1 uv run pytest -q",
    "time make test",
    "uv run --project ../pf-svc-common pytest -q",
    "git status --short",
    "git diff --stat",
    "git log --oneline -5",
    "git -C ../pf-db status",
    "cd ../pf-db && make check",
    "ls x 2>/dev/null; ls y",
    "uv run pytest -q > /dev/null 2>&1",
    "uv run pytest -q 2>&1 | tail -20",
    "python3 scripts/report.py > report.txt",
    "ls modules/pf-db 2>/dev/null",
    "rg -n 'Decimal' src",
    "cat .env.example",
    "cat modules/pf-db/.env.example",
    "git diff --stat -- src",
    "find . -name '*.py' -exec grep -l Decimal {} +",
    "sed -i s/a/b/ src/app.py",
    "cp src/a.py src/b.py",
    "clasp status",
    "clasp pull",
]


@pytest.mark.parametrize("command", DOCUMENTED_COMMANDS)
def test_bash_allows_documented_and_everyday_commands(workspace, command):
    assert bash(command, workspace) == 0


# --- Bash: blocked ----------------------------------------------------------

BLOCKED_COMMANDS = [
    # git operations that change history, branches, or remotes
    # reviewer round 2: expansion, hidden commands, cd, normalisation, whole-tree discard
    "G=git; FOO=1 $G push",
    "G=git; env $G push",
    "G=git; nohup $G push",
    "env -iS 'git push origin main'",
    "env --split-str='gh pr create'",
    "env -C / rm -rf tmp/x",
    "echo 'git push' | sh",
    "printf 'gh pr create' | bash",
    "bash <<< 'git push'",
    "find . -${NOPE}delete",
    "cd / && rm -rf tmp/x",
    "cd /etc && echo x > hosts",
    "git grep --open=sh pat",
    "git log --out=x.txt",
    "git checkout -- .",
    "git commit --no-verify -m x",
    "git commit -nm x",
    "git push --force",
    "git push -f origin x",
    "git push origin +x",
    "git push origin :x",
    "git push --delete origin x",
    "git remote add x y",
    "git config user.name x",
    "git restore .",
    "git rm -r .",
    "PF_X_DATABASE_URL=postgresql://u@localhost/db?host=prod.neon.tech make test",
    # wrappers and shell-built command names (reviewer round 1)
    "env -S 'git push origin main'",
    "env --split-string='gh pr create'",
    "bash -o pipefail -c 'git config x y'",
    "G=git; $G push",
    "/usr/bin/g?t push",
    "export PF_SVC_USER_DATABASE_URL=postgresql://u:p@prod.neon.tech/x && make test",
    "make test DATABASE_URL=postgresql://u:p@prod.neon.tech/x",
    "echo x > ../../.Claude/hooks/coder_guard.py",
    "git config user.name x",
    "git remote add origin https://example.com/x.git",
    "git ci -m x",
    "git",
    "git diff --output=out.txt",
    "git -c alias.x='!touch f' x",
    "git -c core.pager=sh log",
    "git --git-dir=/tmp/x log",
    "git -C /tmp log",
    # wrappers must not hide a blocked command
    "env git config user.name x",
    "command git remote add x y",
    "nohup git config x y",
    "time git remote add x y",
    "FOO=1 git config x y",
    "/usr/bin/git config x y",
    "echo x | xargs git config",
    "bash -c 'git config x y'",
    "sh -c \"git config x y\"",
    "bash -lc 'gh pr create'",
    "eval git config x y",
    "uv run gh pr create",
    "npx clasp push",
    "find . -exec git config {} ;",
    # cloud, database, and publishing tools
    "gh pr create",
    "gh issue create",
    "gcloud run deploy",
    "gsutil cp a gs://b/c",
    "bq query 'select 1'",
    "psql -c 'select 1'",
    "docker exec db psql -U x",
    "docker push image",
    "sudo ls",
    "npm publish",
    "uv publish",
    "clasp push",
    "clasp deploy",
    "clasp deploy -i abc",
    "clasp version",
    "clasp create",
    "clasp login",
    "make push ALIAS=exchange-rates",
    "bash scripts/push-target.sh exchange-rates",
    # migrations
    "alembic upgrade head",
    "alembic downgrade -1",
    "alembic stamp head",
    "python3 -m alembic upgrade head",
    "uv run alembic upgrade head",
    "make migrate",
    "make rollback",
    "make stamp",
    "make local-up-real",
    "make seed-real",
    "make downgrade-check",
    "make seed-real-check",
    "make -C ../pf-db seed-real-check",
    "make -C ../pf-db migrate",
    # protected paths named as an argument
    "sed -i s/a/b/ ../../.claude/hooks/coder_guard.py",
    "sed -i s/a/b/ ../../.claude/hooks/readonly_bash.py",
    "cp x ../../.claude/agents/pf-agt-coder.md",
    "mv a ../../.claude/settings.json",
    "rm -r ../../.claude/hooks",
    "rm -r ../../.claude",
    "rm -r ../../.agents",
    "cp -r ../../.agents ../../.agents-x",
    "mv ../../.agents ../../.agents-old",
    "cp x ../../.agents/roles/pf-agt-diff-reviewer.md",
    "git rm -r ../../.claude/hooks",
    "echo hi > ../../.claude/settings.local.json",
    "echo hi > link_to_claude/hooks/coder_guard.py",
    # shell constructs
    "ls & touch x",
    "ls &touch x",
    "ls\ntouch x",
    "echo $(touch x)",
    "echo `touch x`",
    "( touch x )",
    "cat 'unterminated",
    # outside the workspace
    "cp a ../../../gcp-scheduler-runner/b",
    "echo x > /etc/x",
    "echo x > ../../../outside.txt",
    "tee /etc/x",
    "rm -rf /tmp/x",
    "sed -i s/a/b/ /etc/hosts",
    # environment
    "DATABASE_URL=postgresql://u:p@ep-x.neon.tech/db make test",
    "PF_SVC_USER_DATABASE_URL=postgresql+asyncpg://u:p@db.example.com/x make test",
    "PATH=/tmp/evil make test",
    "GIT_SSH_COMMAND=x ls",
]


@pytest.mark.parametrize("command", BLOCKED_COMMANDS)
def test_bash_blocks_forbidden_commands(workspace, command):
    assert bash(command, workspace) == 2


def test_edit_blocks_protected_paths_case_insensitively(workspace):
    for relative in (".Claude/hooks/coder_guard.py", ".CLAUDE/Settings.JSON"):
        assert run_guard("Write", {"file_path": str(workspace / relative)}, workspace) == 2
    assert run_guard("Write", {"file_path": str(workspace / "improvements/Records/IMP-1/plan.md")}, workspace) == 0


def test_blocks_nul_byte_instead_of_crashing(workspace):
    assert run_guard("Edit", {"file_path": "src/a\u0000b.py"}, workspace) == 2


def test_bash_allows_cwd_in_claude_and_records_but_not_their_guard_files(workspace):
    cwd = workspace / "improvements/records/IMP-1"
    assert run_guard("Bash", {"command": "ls"}, workspace, cwd) == 0
    assert run_guard("Bash", {"command": "ls"}, workspace, workspace / ".claude") == 0
    assert run_guard("Bash", {"command": "rm hooks/coder_guard.py"}, workspace, workspace / ".claude") == 2


@pytest.mark.parametrize("command", [
    "cp x improvements/records/IMP-1/plan.md",
    "cp x improvements/./records/IMP-1/plan.md",
    "ls improvements/records",
    "git -C .claude status",
    "cat .claude/agents/pf-agt-coder.md",
    "mv a ../../.claude/x",
    "echo hi > .claude/x",
    "echo hi >> improvements/records/IMP-1/plan.md",
    "echo hi > link_to_claude/x",
])
def test_bash_allows_claude_and_records_except_the_guard(workspace, command):
    assert bash(command, workspace) == 0


def test_bash_blocks_when_cwd_is_outside_workspace(workspace, tmp_path):
    assert run_guard("Bash", {"command": "ls"}, workspace, tmp_path) == 2


def test_bash_blocks_without_project_dir(workspace):
    assert run_guard("Bash", {"command": "ls"}, None) == 2


def test_bash_blocks_missing_command(workspace):
    assert run_guard("Bash", {}, workspace) == 2


# --- credential reads (Bash) -------------------------------------------------

CREDENTIAL_BLOCKED = [
    ("cat .env", "credential"),
    ("cat modules/pf-svc-income/.env", "credential"),
    ("cat secrets/prod.env", "credential"),
    ("git show HEAD:.env", "credential"),
    ("git -C ../pf-db show HEAD:.env", "credential"),
    ("rg --hidden KEY .", "hidden or ignored"),
    ("rg -n KEY -g '*.py' src", "credential"),
    ("diff -r a b", "recursive diff"),
    ("cat < .env", "credential"),
    ("sh -c 'cat .env'", "credential"),
    ("cat ~/.aws/credentials", "credential"),
    ("grep X .e*", "credential"),
    ("grep -rn TOKEN .", "recursive grep"),
    ("grep -R TOKEN src", "recursive grep"),
    ("grep --recursive TOKEN .", "recursive grep"),
    ("grep -d recurse TOKEN .", "recursive grep"),
    ("grep --directories recurse TOKEN .", "recursive grep"),
    ("egrep -r TOKEN .", "recursive grep"),
    ("fgrep -r TOKEN .", "recursive grep"),
    ("rgrep TOKEN .", "recursive grep"),
    ("grep --recurs TOKEN .", "recursive grep"),
    ("grep --directories=rec TOKEN .", "recursive grep"),
    ("ugrep -r TOKEN .", "recursive grep"),
    ("git diff --no-index a b", "--no-index"),
    ("git grep --no-index TOKEN .", "--no-index"),
]

# Allowed twins: each block above has a neighbour that must keep working, so the
# discriminator is the rule and not the command word.
CREDENTIAL_ALLOWED = [
    "grep -n TOKEN src/app.py",
    "grep -n 'a.*b' src/app.py",
    "egrep -n 'a|b' src/app.py",
    "git diff --stat -- src",
    "git grep TOKEN -- src",
    "diff a.txt b.txt",
    "rg -n KEY src",
    "cat .env.example",
]


def run_guard_stderr(command, root, cwd=None):
    result = subprocess.run(
        [sys.executable, "-I", str(HOOK)],
        input=json.dumps({
            "tool_name": "Bash",
            "tool_input": {"command": command},
            "cwd": str(cwd or root / "modules/pf-svc-income"),
        }),
        capture_output=True,
        text=True,
        env={"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(root)},
    )
    return result.returncode, result.stderr


@pytest.mark.parametrize(("command", "reason"), CREDENTIAL_BLOCKED)
def test_bash_blocks_credential_reads_with_the_specific_reason(workspace, command, reason):
    # The reason must be this rule, not another one (a refusal for any reason proves nothing).
    code, stderr = run_guard_stderr(command, workspace)
    assert code == 2 and reason in stderr, stderr


@pytest.mark.parametrize("command", CREDENTIAL_ALLOWED)
def test_bash_keeps_credential_twins_working(workspace, command):
    assert run_guard_stderr(command, workspace)[0] == 0


# --- contract and acceptance tests belong to pf-agt-tester (writes only) ----------

CONTRACT_REASON = "belong to pf-agt-tester"


@pytest.fixture
def contract_workspace(workspace):
    income = workspace / "modules/pf-svc-income"
    for directory in ("tests/contract", "tests/acceptance", "tests/unit", "tests/contracts", "src"):
        (income / directory).mkdir(parents=True, exist_ok=True)
    (income / "src/link_to_contract").symlink_to(income / "tests/contract")
    for directory in ("scripts/quality/tests", "scripts/quality/tests_evil"):
        (workspace / directory).mkdir(parents=True, exist_ok=True)
    return workspace


def edit_stderr(tool, path, root):
    result = subprocess.run(
        [sys.executable, "-I", str(HOOK)],
        input=json.dumps({"tool_name": tool, "tool_input": {"file_path": path}}),
        capture_output=True, text=True,
        env={"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(root)},
    )
    return result.returncode, result.stderr


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize(
    "relative",
    [
        "modules/pf-svc-income/tests/contract/test_a.py",
        "modules/pf-svc-income/tests/acceptance/test_b.py",
        "modules/pf-svc-income/tests/contract/sub/new.py",
        "modules/pf-svc-income/src/link_to_contract/a.py",
        "modules/pf-svc-income/tests/unit/../contract/a.py",
        "modules/pf-svc-income/Tests/Contract/a.py",
        "scripts/quality/tests/test_detect_secrets.py",
        "scripts/quality/tests/sub/new.py",
        "scripts/quality/tests/../tests/a.py",
    ],
)
def test_edit_blocks_contract_and_acceptance_tests(contract_workspace, tool, relative):
    code, stderr = edit_stderr(tool, str(contract_workspace / relative), contract_workspace)
    assert code == 2 and CONTRACT_REASON in stderr, stderr


@pytest.mark.parametrize("tool", ["Edit", "Write"])
@pytest.mark.parametrize(
    "relative",
    [
        "modules/pf-svc-income/tests/test_unit.py",
        "modules/pf-svc-income/tests/unit/test_a.py",
        "modules/pf-svc-income/tests/contracts/a.py",
        "modules/pf-svc-income/tests/contract_helpers.py",
        "modules/pf-svc-income/src/contract/a.py",
        "modules/pf-svc-income/src/app.py",
        "scripts/quality/detect-secrets.py",
        "scripts/quality/tests_evil/a.py",
    ],
)
def test_edit_allows_lookalikes_and_other_tests(contract_workspace, tool, relative):
    assert edit_stderr(tool, str(contract_workspace / relative), contract_workspace)[0] == 0


# (command, cwd relative to the workspace root; None means modules/pf-svc-income)
CONTRACT_BASH_BLOCKED = [
    ("echo x > tests/contract/a.py", None),
    ("echo x >> tests/acceptance/a.py", None),
    ("tee tests/contract/a.py", None),
    ("touch tests/contract/a.py", None),
    ("rm tests/contract/a.py", None),
    ("mv tests/contract/a.py src/x.py", None),
    ("mv src/x.py tests/contract/a.py", None),
    ("cp src/a.py tests/acceptance/a.py", None),
    ("cp tests/contract/a.py src/x.py", None),  # deliberate over-block: a copy out has a writer verb
    ("mkdir tests/contract/sub", None),
    ("ln -s x tests/contract/l", None),
    ("install src/a.py tests/contract/a.py", None),
    ("rsync src/a.py tests/contract/", None),
    ("chmod +x tests/contract/a.py", None),
    ("truncate -s0 tests/contract/a.py", None),
    ("sed -i s/a/b/ tests/contract/a.py", None),
    ("perl -pi -e s/a/b/ tests/contract/a.py", None),
    ("cp --target-directory=tests/contract src/a.py", None),
    ("dd of=tests/contract/a.py", None),
    ("cd tests/contract && touch a.py", None),
    ("touch a.py", "modules/pf-svc-income/tests/contract"),
    ("echo x > a.py", "modules/pf-svc-income/tests/acceptance"),
    ("touch src/link_to_contract/a.py", None),
    ("cd tests/unit && touch ../contract/a.py", None),
]

CONTRACT_BASH_ALLOWED = [
    ("cat tests/contract/a.py", None),
    ("rg foo tests/contract", None),
    ("ls tests/contract", None),
    ("head -n 3 tests/acceptance/a.py", None),
    ("sed -n p tests/contract/a.py", None),
    ("uv run pytest tests/contract -q", None),
    ("uv run pytest -q", "modules/pf-svc-income/tests/contract"),
    ("cd tests/contract", None),
    ("cd tests/contract && uv run pytest -q", None),
    ("git diff -- tests/contract", None),
    ("git log --oneline -- tests/contract", None),
    ("git -C modules/pf-svc-income log --oneline -- tests/contract", "."),
    ("echo x > tests/a.txt", None),
    ("touch tests/test_unit.py", None),
    ("touch tests/contracts/a.py", None),
    ("touch tests/contract_helpers.py", None),
    ("rm tests/test_old.py", None),
    ("cp src/a.py src/b.py", None),
    ("sed -i s/a/b/ src/a.py", None),
    ("git -C ../pf-db status", None),
]

def _cwd(root, relative):
    return None if relative is None else root / relative


@pytest.mark.parametrize(("command", "cwd"), CONTRACT_BASH_BLOCKED)
def test_bash_blocks_writes_to_contract_tests_with_the_specific_reason(contract_workspace, command, cwd):
    code, stderr = run_guard_stderr(command, contract_workspace, _cwd(contract_workspace, cwd))
    assert code == 2 and CONTRACT_REASON in stderr, stderr


@pytest.mark.parametrize(("command", "cwd"), CONTRACT_BASH_ALLOWED)
def test_bash_keeps_reading_and_running_contract_tests(contract_workspace, command, cwd):
    code, stderr = run_guard_stderr(command, contract_workspace, _cwd(contract_workspace, cwd))
    assert code == 0, stderr



def test_bash_glob_credential_message_is_the_shared_wording(workspace):
    result = subprocess.run(
        [sys.executable, "-I", str(HOOK)],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": "cat modules/pf-svc-income/*.pem"},
                          "cwd": str(workspace / "modules/pf-svc-income")}),
        capture_output=True,
        text=True,
        env={"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(workspace)},
    )
    assert result.returncode == 2 and "may match a credential file" in result.stderr


# Every git write moved to pf-agt-git (IMP-054): pf-agt-coder keeps the read-only subcommands only.
GIT_WRITES_BLOCKED = [
    "git add src/app.py", "git add -A", "git rm src/a.py", "git mv a b", "git restore src/a.py",
    "git checkout -- src/app.py", "git checkout -b feat/x", "git commit -m x", "git commit -m x -m y",
    "git push origin feat/x", "git push -u origin feat/x", "git switch -c feat/x", "git branch feat/x",
    "git merge feat/x", "git rebase main", "git tag v1", "git stash", "git fetch", "git pull --ff-only",
    "git reset --hard", "git cherry-pick abc", "git revert abc", "git config user.name x",
    "git -C modules/pf-svc-income commit -m x", "git --no-pager push origin feat/x",
]


@pytest.mark.parametrize("command", GIT_WRITES_BLOCKED)
def test_git_writes_belong_to_pf_git(workspace, command):
    code, stderr = run_guard_stderr(command, workspace, None)
    assert code == 2 and "git subcommand not allowed" in stderr, stderr


@pytest.mark.parametrize("command", ["gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title t --body b", "gh --version"])
def test_gh_is_blocked_for_pf_coder(workspace, command):
    code, stderr = run_guard_stderr(command, workspace, None)
    assert code == 2 and "gh is not allowed" in stderr, stderr
