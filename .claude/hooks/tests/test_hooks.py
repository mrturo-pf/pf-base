"""Tests for .claude/hooks/readonly_bash.py and .claude/hooks/tests_only.py.

Each hook runs as a subprocess with the same JSON payload Claude Code sends, so the
tests prove the exit code the agent would see, not internal functions.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent


def run_hook(name: str, tool_input: dict, env: dict | None = None) -> int:
    result = subprocess.run(
        [sys.executable, "-I", str(HOOKS / name)],
        input=json.dumps({"agent_id": "t", "agent_type": "pf-agt-code-explorer", "tool_input": tool_input}),
        capture_output=True,
        text=True,
        env=env if env is not None else {"PATH": os.environ["PATH"]},
    )
    return result.returncode


# --- readonly_bash.py -------------------------------------------------------

ALLOWED_COMMANDS = [
    "ls -la modules",
    "cat AGENTS.md",
    "rg -n 'Decimal' modules/pf-svc-income/src",
    "rg -n 'a;b|c&&d' file.py",
    "git log --oneline -20",
    "git --no-pager log -1",
    "git diff HEAD~1 -- src/",
    "git status --porcelain && git diff --stat",
    "find . -name '*.py' -type f",
    "rg -n 'X-Request-ID' modules",
    "sort file.txt | uniq -c | sort -rn | head",
    "uniq -f 1 -c",
    "tail -n 50 log.txt",
    "ls modules 2>/dev/null",
    "rg foo bar 2>&1 | head",
    "cat file.txt | tr a-z A-Z",
    "git log --oneline --no-textconv -3",
    "sort --reverse --numeric-sort a.txt",
    "tail --lines=5 log.txt",
    "rg --line-number --ignore-case foo .",
    "rg 'a{2}$' file.txt",
    "ls x 2>/dev/null; ls y",
    "rg \"cost: 5$\" file.txt",
]

BLOCKED_COMMANDS = [
    # Background operator hides a second command.
    "ls & touch PWNED",
    "ls &touch PWNED",
    # Options that write a file.
    "uniq a.txt out.txt",
    "uniq -c a.txt",
    "sort -o out.txt a.txt",
    "sort -ro out.txt a.txt",
    "sort --output=out.txt a.txt",
    "git diff --output=out.txt",
    "git log --output=out.txt -1",
    "git show --output out.txt",
    "find . -fprint0 out.txt",
    "find . -fprint out.txt",
    "find . -delete",
    "find . -exec rm {} ;",
    "file -C -m magic",
    "file --compile -m magic",
    # Options that run another program.
    "rg --pre ./x.sh foo .",
    "rg --pre=sh foo .",
    "rg --pre-glob '*.py' --pre sh foo",
    "sort --compress-program=sh a.txt",
    # Abbreviated long options (getopt_long accepts unique prefixes).
    "sort --out=out.txt a.txt",
    "sort --compress-prog=sh a.txt",
    "sort --comp=sh a.txt",
    "git log --out=out.txt -1",
    "git diff --ext-diff",
    "git diff --ext",
    "git log -p --text",
    "file --comp -m magic",
    "tail --fol log.txt",
    "tail --ret log.txt",
    "rg --pr ./x.sh foo .",
    "rg --hostname-bin=sh foo .",
    # Shell expansion happens after the hook has read the text.
    "find . -${NOPE}delete",
    "sort --{output=/tmp/o,reverse} f",
    "rg --{pre=sh,x} foo .",
    "git log --{output=x,stat}",
    "git -C ${NOPE}/tmp log",
    "echo $HOME",
    "echo ${HOME}",
    "echo $'a'",
    "git diff --ext-diff",
    "git log -p --textconv",
    "git -c alias.x='!touch f' x",
    "git -c core.pager=sh log",
    "git -C /tmp log",
    "git --exec-path=/tmp log",
    "git --git-dir=/tmp/x log",
    # Commands that never end.
    "tail -f log.txt",
    "tail -qf log.txt",
    "tail --follow=name log.txt",
    # Writes, other commands, and shell constructs.
    "ls > out.txt",
    "ls >> out.txt",
    "ls 1>out.txt",
    "ls 2>err.txt",
    "ls\ntouch x",
    "ls\rtouch x",
    "ls; touch x",
    "ls | tee out.txt",
    "echo $(touch x)",
    "echo `touch x`",
    "diff <(ls) <(ls)",
    "( touch x )",
    "{ touch x; }",
    "FOO=1 ls",
    "/bin/rm -rf x",
    "rm -rf x",
    "git commit -m x",
    "git push",
    "git checkout -- src/app.py",
    "git",
    "cat 'unterminated",
]


@pytest.mark.parametrize("command", ALLOWED_COMMANDS)
def test_readonly_allows_read_only_commands(command):
    assert run_hook("readonly_bash.py", {"command": command}) == 0


@pytest.mark.parametrize("command", BLOCKED_COMMANDS)
def test_readonly_blocks_writes_and_execution(command):
    assert run_hook("readonly_bash.py", {"command": command}) == 2


@pytest.mark.parametrize(
    "command",
    [
        "cat modules/x/.env",
        "cat .env.local",
        "head -n1 ./.env",
        "rg token modules/x/secrets/prod.txt",
        "cat server.pem",
        "cat a/id.key",
        "cat gcp-credentials.json",
        "rg --file=.env x",
        "git show HEAD:modules/x/.env",
        "git show HEAD:.env",
        "git show :.env",
        "git cat-file -p HEAD:secrets/prod.txt",
        "cat Secrets/x",
        "cat .en?",
        "cat *.pem",
        "cat ~/.netrc",
        "rg -f.env x",
        "rg --hidden x modules",
        "rg -uu x modules",
        "rg --no-ignore x",
        "rg -g '.env*' KEY .",
        "rg --glob='*.pem' x .",
        "rg -nuu x modules",
        "rg -. x modules",
        "rg . .e*",
        "cat ~/.aws/credentials",
        "cat .git-credentials",
        "cat prod.env",
        "cat .env~",
        "cut -c1-3 .e*",
        "rg -A 3 x .env",
        "rg -ePASSWORD modules/pf-db/.env",
        "rg -- '-|' .env",
        "rg -nf .env",
        "diff -r modules/a modules/b",
        "diff --recursive a b",
        "git diff --no-index a b",
        "git diff --no-index /dev/null .e*",
        "cat .clasprc.json",
        "rg --regexp=PASSWORD modules/pf-db/.env",
        "rg . ~/.ssh",
        "git diff ~/.aws ~/.ssh",
        "cat access_tokens.db",
        "cat adc.json",
        "cat sa-key.json",
        "cat serviceAccountKey.json",
        "cat sa_key.json",
        "cat key.json",
        "cat keys.json",
        "cat my-key.json",
        "cat AuthKey_ABC.p8",
        "cat release.keystore",
        "cat .htpasswd",
    ],
)
def test_readonly_blocks_credential_files(command):
    result = subprocess.run(
        [sys.executable, "-I", str(HOOKS / "readonly_bash.py")],
        input=json.dumps({"agent_id": "t", "agent_type": "pf-agt-code-explorer", "tool_input": {"command": command}}),
        capture_output=True, text=True, env={"PATH": os.environ["PATH"]},
    )
    # The reason must be a credential or hidden-file rule, not a crash (exit 2 alone proves little).
    assert result.returncode == 2 and any(
        reason in result.stderr for reason in ("credential", "hidden or ignored", "runs a program", "recursive diff")
    )


@pytest.mark.parametrize("command", [
        "cat modules/x/.env.example",
        "rg secret_manager src",
        "ls modules",
        "rg credentials docs",
        "rg secrets modules/x",
        "rg get_credentials src",
        "rg '\\.pem' docs",
        "git log --grep=credentials",
        "find . -iname '*credential*'",
        "rg -n token README.md",
        "rg 'foo.*bar' src",
        "tr '[:upper:]' '[:lower:]'",
        "wc -l docs/agents/hardening.md",
        "git log -p -- '*.py'",
        "rg -A 3 'foo.*bar' README.md",
        "rg -m 5 'a*b' README.md",
        "rg process.env docs",
        "rg -M 200 process.env docs",
        "rg config.key README.md",
        "cat modules/pf-sheets/scripts/generate-clasp-credentials.sh",
        "cat monkey.json",  # `key.json` needs a separator before it; pins the regex against widening
    ])
def test_readonly_allows_non_credential_files(command):
    assert run_hook("readonly_bash.py", {"command": command}) == 0


def run_readonly_in(command: str, root: Path | None) -> int:
    env = {"PATH": os.environ["PATH"]}
    if root is not None:
        env["CLAUDE_PROJECT_DIR"] = str(root)
    return run_hook("readonly_bash.py", {"command": command}, env=env)


@pytest.mark.parametrize(
    "command,expected",
    [
        ("git -C modules/pf-db status", 0),
        ("git -C modules/pf-db diff --stat", 0),
        ("git --no-pager -C modules/pf-db log -1", 0),
        ("git -C . status", 0),
        ("git -C /tmp status", 2),
        ("git -C ../outside status", 2),
        ("git -C modules/pf-db -c core.pager=sh log", 2),
        ("git -C modules/pf-db commit -m x", 2),
        ("git -C", 2),
        ("git -C modules/pf-db diff --output=out.txt", 2),
    ],
)
def test_readonly_git_dash_c_only_inside_workspace(tmp_path, command, expected):
    (tmp_path / "modules/pf-db").mkdir(parents=True)
    assert run_readonly_in(command, tmp_path) == expected


def test_readonly_git_dash_c_sibling_runner_is_read_only(tmp_path):
    root = tmp_path / "pf"
    (root / "modules").mkdir(parents=True)
    (tmp_path / "gcp-scheduler-runner" / "test").mkdir(parents=True)
    (tmp_path / "other").mkdir()
    (tmp_path / "gcp-scheduler-runner" / "escape").symlink_to(tmp_path / "other")
    for command, expected in [
        ("git -C ../gcp-scheduler-runner status", 0),
        ("git -C ../gcp-scheduler-runner/test diff --stat", 0),
        ("git -C ../gcp-scheduler-runner commit -m x", 2),
        ("git -C ../gcp-scheduler-runner diff --output=x", 2),
        ("git -C ../other status", 2),
        ("git -C ../gcp-scheduler-runner-evil status", 2),
        ("git -C ../gcp-scheduler-runner/.. status", 2),
        ("git -C ../gcp-scheduler-runner/../other status", 2),
        ("git -C ~/gcp-scheduler-runner status", 2),
        ("git -C ../gcp-scheduler-runner show HEAD:.env", 2),
        ("git -C ../gcp-scheduler-runner/escape status", 2),
        ("git -C . --no-pager -C ../gcp-scheduler-runner status", 2),
        ("git -C../gcp-scheduler-runner status", 2),
        ("git --git-dir=../gcp-scheduler-runner/.git status", 2),
        ("git -C ../gcp-scheduler-runner -C ../pf status", 2),  # -C is cumulative: allow one
        ("git -C . -C ../gcp-scheduler-runner status", 2),
    ]:
        assert run_readonly_in(command, root) == expected, command


def test_readonly_glob_message_says_glob_not_a_plain_credential_read():
    result = subprocess.run(
        [sys.executable, "-I", str(HOOKS / "readonly_bash.py")],
        input=json.dumps({"agent_id": "t", "agent_type": "pf-agt-code-explorer", "tool_input": {"command": "wc -l modules/x/src/*.py"}}),
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2
    assert "glob" in result.stderr and "name the files" in result.stderr


def test_readonly_git_dash_c_blocked_without_project_dir():
    assert run_readonly_in("git -C modules/pf-db status", None) == 2


@pytest.mark.parametrize("hook", ["readonly_bash.py", "tests_only.py"])
@pytest.mark.parametrize("raw", ["[]", "null", "42", '"text"'])
def test_hooks_block_json_that_is_not_an_object(hook, raw, tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", str(HOOKS / hook)],
        input=raw,
        capture_output=True,
        text=True,
        env={"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(tmp_path)},
    )
    assert result.returncode == 2


def test_tests_only_blocks_nul_byte_instead_of_crashing(tmp_path):
    env = {"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(tmp_path)}
    assert run_hook("tests_only.py", {"file_path": "modules/x/tests/a\u0000b.py"}, env=env) == 2


def test_readonly_blocks_nul_byte_instead_of_crashing():
    env = {"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": "/"}
    assert run_hook("readonly_bash.py", {"command": "git -C a\u0000b status"}, env=env) == 2


def test_readonly_blocks_unreadable_input():
    result = subprocess.run(
        [sys.executable, "-I", str(HOOKS / "readonly_bash.py")],
        input="not json",
        capture_output=True,
        text=True,
    )
    assert result.returncode == 2


# --- tests_only.py ----------------------------------------------------------


@pytest.fixture
def workspace(tmp_path):
    root = tmp_path / "pf"
    (root / "modules/pf-svc-income/tests").mkdir(parents=True)
    (root / "modules/pf-svc-income/src").mkdir(parents=True)
    (root / "modules/pf-svc-common/scripts/tests").mkdir(parents=True)
    (root / "scripts/quality/tests").mkdir(parents=True)
    (root / "scripts/quality/detect-secrets.py").write_text("x = 1\n")
    (root / "scripts/quality/tests/link_to_script.py").symlink_to(
        root / "scripts/quality/detect-secrets.py"
    )
    (root / "scripts/quality/tests_evil").mkdir()
    (root / "modules/pf-svc-income/tests/link_to_src").symlink_to(
        root / "modules/pf-svc-income/src"
    )
    (root / "modules/pf-svc-income/tests/link_file.py").symlink_to(
        root / "modules/pf-svc-income/src/app.py"
    )
    outside = tmp_path / "elsewhere/modules/x/tests"
    outside.mkdir(parents=True)
    return root


def run_tests_only(path: str, root: Path | None) -> int:
    env = {"PATH": os.environ["PATH"]}
    if root is not None:
        env["CLAUDE_PROJECT_DIR"] = str(root)
    return run_hook("tests_only.py", {"file_path": path}, env=env)


@pytest.mark.parametrize(
    "relative",
    [
        "modules/pf-svc-income/tests/test_payroll.py",
        "modules/pf-svc-income/tests/unit/test_tax.py",
        "modules/pf-svc-income/tests/conftest.py",
        # pf-agt-tester owns these folders: the pf-agt-coder block must not reach it.
        "modules/pf-svc-income/tests/contract/test_x.py",
        "modules/pf-svc-income/tests/acceptance/test_y.py",
        "modules/pf-svc-income/tests/contract/sub/z.py",
        "modules/pf-svc-common/scripts/tests/test_check_docs.py",
        "scripts/quality/tests/test_detect_secrets.py",
        "modules/pf-sheets/tests/domain.test.js",
        "modules/pf-svc-income/conftest.py",
    ],
)
def test_tests_only_allows_test_files(workspace, relative):
    assert run_tests_only(str(workspace / relative), workspace) == 0


def test_tests_only_allows_relative_path_from_root(workspace):
    assert run_tests_only("modules/pf-svc-income/tests/test_a.py", workspace) == 0


@pytest.mark.parametrize(
    "relative",
    [
        "modules/pf-svc-income/src/app.py",
        "modules/pf-svc-income/tests/../src/app.py",
        "modules/pf-svc-income/tests/link_to_src/app.py",
        "modules/pf-svc-income/tests/link_file.py",
        "modules/pf-svc-income/tests",
        "modules/pf-svc-income/pyproject.toml",
        ".claude/hooks/tests_only.py",
        "scripts/quality/detect-secrets.py",
        "scripts/quality/tests",
        "scripts/quality/tests/../detect-secrets.py",
        "scripts/other/tests/test_x.py",
        "scripts/quality/tests/link_to_script.py",
        "scripts/quality/tests_evil/x.py",
        "AGENTS.md",
        "modules/pf-sheets/src/domain/index.js",
        "modules/pf-sheets/jest.config.js",
        "modules/pf-svc-income/src/conftest.py",
        "modules/pf-svc-income/conftest.py.bak",
        "modules/pf-svc-income/sub/conftest.py",
        "postman/scripts/run-postman-smoke.py",
    ],
)
def test_tests_only_blocks_non_test_files(workspace, relative):
    assert run_tests_only(str(workspace / relative), workspace) == 2


def test_tests_only_blocks_test_dirs_outside_workspace(workspace, tmp_path):
    path = tmp_path / "elsewhere/modules/x/tests/evil.py"
    assert run_tests_only(str(path), workspace) == 2


def test_tests_only_blocks_without_project_dir(workspace):
    path = workspace / "modules/pf-svc-income/tests/test_a.py"
    assert run_tests_only(str(path), None) == 2


# --- tests_only.py: sibling runner repository --------------------------------


@pytest.fixture
def runner(workspace, tmp_path):
    base = tmp_path / "gcp-scheduler-runner"
    (base / "test/http_executor").mkdir(parents=True)
    (base / "src").mkdir()
    (base / "src/app.py").write_text("x = 1\n")
    (base / "test/link_to_src.py").symlink_to(base / "src/app.py")
    (base / "test/link_dir").symlink_to(base / "src")
    return base


def test_tests_only_allows_runner_test_python_files(workspace, runner):
    assert run_tests_only(str(runner / "test/http_executor/test_new.py"), workspace) == 0
    assert run_tests_only(str(runner / "test/helpers_workload_auth.py"), workspace) == 0


@pytest.mark.parametrize(
    "relative",
    [
        "src/app.py",  # production code
        "test/notes.txt",  # not a Python file
        "test/link_to_src.py",  # symlink that resolves to production code
        "test/link_dir/new.py",  # symlinked directory that resolves to production code
        "Dockerfile",
        ".github/workflows/deploy.yml",
        "../gcp-scheduler-runner-evil/test/x.py",  # other sibling with a similar name
    ],
)
def test_tests_only_blocks_runner_non_test_files(workspace, runner, relative):
    assert run_tests_only(str(runner / relative), workspace) == 2


def test_readonly_blocks_grep():
    # grep is ugrep on the dev host (--filter runs a program), so only rg is allowed.
    assert run_hook("readonly_bash.py", {"command": "grep x README.md"}) == 2
