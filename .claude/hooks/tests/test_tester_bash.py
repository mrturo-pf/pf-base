"""Tests for .claude/hooks/tester_bash.py.

The hook runs as a subprocess with the JSON payload Claude Code sends, so the tests
prove the exit code the agent would see.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parent.parent / "tester_bash.py"
WORKSPACE = Path(__file__).resolve().parents[3]


def run_tester_bash(command, project_dir=None) -> int:
    env = {"PATH": os.environ["PATH"]}
    if project_dir is not None:
        env["CLAUDE_PROJECT_DIR"] = str(project_dir)
    result = subprocess.run(
        [sys.executable, "-I", str(HOOK)],
        input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
        capture_output=True,
        text=True,
        env=env,
    )
    return result.returncode


ALLOWED = [
    "cat modules/x/.env.example",
    "ls x 2>/dev/null; ls y",
    "make test -j4",
    "make test PF_X=1",
    # Directory forms: a subagent shell starts at the workspace root on every call.
    "cd modules/pf-svc-income && uv run pytest -q",
    "cd modules/pf-sheets && npx jest",
    "git -C modules/pf-svc-income status",
    "make -C modules/pf-svc-income test",
    "uv run --directory modules/pf-svc-income pytest -q",
    # Everything readonly_bash.py allows.
    "ls -la modules",
    "cat AGENTS.md",
    "rg -n Decimal modules/pf-svc-income/tests",
    "git status --porcelain && git diff --stat",
    "git diff --check",
    "find . -name '*.py' -type f",
    "sort file.txt | uniq -c | head",
    "ls modules 2>/dev/null",
    # Documented test and lint commands.
    "uv run pytest -q",
    "uv run pytest tests/test_a.py -k payroll -x",
    "uv run pytest --cov=src --cov-report=term-missing",
    "uv run ruff check src tests",
    "make test",
    "make test-cov",
    "make dead-code",
    "make typecheck",
    "make duplicate-code-tests",
    "npx jest",
    "npx jest --coverage tests/domain.test.js",
    "npx eslint src tests",
    "npm test",
    "npm run lint",
    "npm run test:coverage",
    "python3 -m unittest discover -s scripts/tests",
    "python3 scripts/check_docs.py --root .",
    "python3 -m py_compile scripts/check_docs.py",
    "bash -n scripts/a.sh",
    "jq empty pf-ecosystem.postman_collection.json",
    "PF_SVC_USER_DATABASE_URL=postgresql+asyncpg://pf_db:pf_db@localhost:5432/pf_db make test",
    "uv run pytest -q && uv run ruff check src tests",
    "uv run pytest -q 2>&1 | tail -30",
]

BLOCKED = [
    "cat .env",
    "rg --hidden KEY .",
    # Shell expansion hides the real command or option (reviewer round 2).
    "make -C/tmp test",
    "make --directory=/tmp test",
    "make test PYTEST_ADDOPTS=--junitxml=src/app.py",
    "make test PYTHONPATH=/tmp/evil",
    "make --eval=x test",
    "uv run pytest --junit${X}xml=src/app.py",
    "uv run pytest -{p,x}evil",
    "uv run pytest --cov-report html:../src",
    "G=git; env $G push",
    "echo 'git push' | sh",
    "sh",
    "git -C ${NOPE}/tmp log",
    "PF_SVC_USER_DATABASE_URL=postgresql://u@localhost/db?host=prod.neon.tech make test",
    "cd /etc && uv run pytest -q",
    "cd ../outside && make test",
    "cd .claude && ls",
    "cd modules a b",
    "git -C /tmp status",
    "make -C /tmp test",
    "uv run --directory /tmp pytest",
    "uv run pytest -pevil",
    "uv run pytest -oaddopts=x",
    "uv run pytest -cevil.ini",
    "make -f evil.mk test",
    "make --file=evil.mk test",
    "export PF_SVC_USER_DATABASE_URL=postgresql://u@prod.neon.tech/x && make test",
    "make test DATABASE_URL=postgresql://u:p@prod.neon.tech/x",
    "$G test",
    "/bin/m?ke test",
    # Writes.
    "sed -i s/a/b/ src/app.py",
    "sed -i.bak s/a/b/ src/app.py",
    "tee out.txt",
    "ls | tee out.txt",
    "cp a b",
    "mv a b",
    "touch x",
    "rm x",
    "mkdir d",
    "ln -s a b",
    "ls > out.txt",
    "ls >> out.txt",
    "ls 2>err.txt",
    # Git commands that change the tree or history.
    "git checkout -- src/app.py",
    "git checkout main",
    "git restore src/app.py",
    "git stash",
    "git commit -m x",
    "git push",
    "git add -A",
    "git diff --output=out.txt",
    # Lint and format targets that rewrite production code.
    "make lint",
    "make check",
    "make install",
    "make migrate",
    "make test lint",
    "make -C x lint",
    "uv run ruff check --fix src",
    "uv run ruff check --unsafe-fixes src",
    "uv run ruff format src",
    "npx eslint --fix src",
    "npx jest --outputFile=src/app.js",
    "npx jest --config evil.config.js",
    # Test runners with options that write or load code.
    "uv run pytest --junitxml=src/app.py",
    "uv run pytest --junit=src/app.py",
    "uv run pytest --base /tmp/x",
    "uv run pytest --basetemp=src",
    "uv run pytest -p evil_plugin",
    "uv run pytest -c evil.ini",
    "uv run pytest --cov-report=json:src/x.json",
    # Anything that is not a documented command.
    "uv run python scripts/x.py",
    "uv sync",
    "npm install",
    "npm run build",
    "python3 -c 'print(1)'",
    "python3 scripts/other.py",
    "python3 -m pip install x",
    "bash script.sh",
    "bash -c 'touch x'",
    "jq . file.json",
    "curl https://example.com",
    "gh pr list",
    "rg --pre sh foo .",
    # A program is matched by its bare name: a path could be a script planted under tests/.
    "modules/pf-svc-income/tests/make test",
    "/tmp/x/make test",
    "./uv run pytest",
    "/tmp/x/npx jest",
    "modules/pf-svc-income/tests/cd .",
    "./cd modules",
    "git -C ../gcp-scheduler-runner status",  # tester paths stay inside the workspace
    "git -C modules/pf-db -C ../gcp-scheduler-runner status",  # a second -C is cumulative
    # Shell constructs.
    "ls & touch x",
    "ls; touch x",
    "ls\ntouch x",
    "echo $(touch x)",
    "echo `touch x`",
    "( touch x )",
    "cat 'unterminated",
    # Environment prefixes.
    "FOO=1 make test",
    "PATH=/tmp/evil make test",
    "PF_X=1 ls",
    "PF_SVC_USER_DATABASE_URL=postgresql+asyncpg://u:p@ep-x.neon.tech/db make test",
    "PF_SVC_USER_DATABASE_URL=postgresql://u:p@db.example.com:5432/x make test",
    "PF_X=1",
]


@pytest.mark.parametrize("command", ALLOWED)
def test_tester_allows_read_only_and_documented_test_commands(command):
    assert run_tester_bash(command, WORKSPACE) == 0


@pytest.mark.parametrize("command", BLOCKED)
def test_tester_blocks_everything_else(command):
    assert run_tester_bash(command, WORKSPACE) == 2


def test_tester_blocks_unreadable_input():
    result = subprocess.run(
        [sys.executable, "-I", str(HOOK)], input="not json", capture_output=True, text=True
    )
    assert result.returncode == 2


def test_tester_blocks_missing_command():
    result = subprocess.run(
        [sys.executable, "-I", str(HOOK)],
        input=json.dumps({"tool_input": {}}),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2


# --- sibling runner repository (gcp-scheduler-runner) --------------------------


def runner_paths(tmp_path):
    workspace = tmp_path / "pf"
    runner = tmp_path / "gcp-scheduler-runner"
    (workspace).mkdir()
    (runner / "test").mkdir(parents=True)
    (runner / "src").mkdir()
    return workspace, runner


def test_tester_allows_runner_test_commands(tmp_path):
    workspace, runner = runner_paths(tmp_path)
    py, black, isort = (str(runner / ".venv/bin" / t) for t in ("python", "black", "isort"))
    tests = str(runner / "test")
    new = str(runner / "test/http_executor/test_new.py")
    for command in (
        f"{py} -m pytest {tests} -q",
        f"{py} -m pytest {new} -x -k workload_auth --tb=short",
        f"{black} --check {new}",
        f"{black} --check --line-length=100 {tests}",
        f"{isort} --check-only {new}",
        f"{py} -m pytest {tests} -q && {isort} --check-only {new}",
    ):
        assert run_tester_bash(command, workspace) == 0, command


def test_tester_blocks_runner_pytest_without_a_test_path(tmp_path):
    workspace, runner = runner_paths(tmp_path)
    py = str(runner / ".venv/bin/python")
    assert run_tester_bash(f"{py} -m pytest", workspace) == 2
    assert run_tester_bash(f"{py} -m pytest -q", workspace) == 2
    assert run_tester_bash(f"PF_X=1 {py} -m pytest {runner / 'test'}", workspace) == 2


def test_tester_blocks_runner_commands_that_could_change_code(tmp_path):
    workspace, runner = runner_paths(tmp_path)
    py, black, isort, pylint = (
        str(runner / ".venv/bin" / t) for t in ("python", "black", "isort", "pylint")
    )
    src = str(runner / "src/app.py")
    tests = str(runner / "test")
    for command in (
        f"{black} {tests}",  # would rewrite files: --check is required
        f"{isort} {tests}",  # would rewrite files: --check-only is required
        f"{black} --check {src}",  # not under test/
        f"{py} -m pytest {src}",
        f"{py} -m pytest {tests} -o addopts=",
        f"{py} -m pytest {tests} -p other_plugin",
        f"{py} -m pytest {tests} --cov-report=xml:/tmp/x.xml",
        f"{py} -m pytest {tests} -k 'a; touch x'",
        f"{py} -c 'print(1)'",
        f"{py} src/app.py",
        f"{pylint} {tests}",
        f"{runner}/.venv/bin/pip install x",
        f"{runner}/.venv/bin/../../src/app.py",
        f"{tmp_path}/other/.venv/bin/python -m pytest {tests}",
        f"{py} -m pytest ../gcp-scheduler-runner/test",  # relative paths are not accepted
    ):
        assert run_tester_bash(command, workspace) == 2, command


def test_tester_blocks_runner_commands_without_project_dir(tmp_path):
    _, runner = runner_paths(tmp_path)
    py = str(runner / ".venv/bin/python")
    assert run_tester_bash(f"{py} -m pytest {runner / 'test'} -q") == 2



def test_tester_names_the_credential_rule_as_the_reason():
    # A refusal must say why; "command not allowed: cat" hid the real rule (and `cat` of a normal file works).
    def reason(command):
        result = subprocess.run(
            [sys.executable, "-I", str(HOOK)],
            input=json.dumps({"tool_name": "Bash", "tool_input": {"command": command}}),
            capture_output=True, text=True, env={"PATH": os.environ["PATH"]},
        )
        return result.returncode, result.stderr

    assert "credential" in reason("cat .env")[1]
    assert reason("cat README.md")[0] == 0
    assert "command not allowed for pf-agt-tester: touch" in reason("touch x")[1]
