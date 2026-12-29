"""git_guard.py: the exact git and gh write forms of the pf-agt-git agent (IMP-054).

Real repositories under tmp_path: no network and no GitHub; the remote-tracking ref origin/main is made by hand.
"""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOOKS))

import git_guard  # noqa: E402
from readonly_bash import credential_problem  # noqa: E402

HOOK = HOOKS / "readonly_bash.py"
PUSH = "push -u origin refs/heads/feat/x:refs/heads/feat/x"
GH = "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title t --body b"


def git(repo, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t.t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t.t")
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True, env=env).stdout


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    root = (tmp_path / "pf").resolve()
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / "a.txt").write_text("a")
    git(root, "add", "a.txt")
    git(root, "commit", "-q", "-m", "init")
    git(root, "update-ref", "refs/remotes/origin/main", "HEAD")
    git(root, "remote", "add", "origin", "https://github.com/mrturo-pf/pf-base.git")
    git(root, "switch", "-q", "-c", "feat/x")
    (root / "b.txt").write_text("b")
    git(root, "add", "b.txt")
    git(root, "commit", "-q", "-m", "work")
    return root


def verdict(root, line):
    return git_guard.evaluate(f"git -C {root} {line}", str(root), credential_problem)


def test_reads_and_other_commands_pass_to_the_read_only_rules(ws):
    for line in ("status", "log --oneline", "diff --cached --name-only", "show HEAD"):
        assert verdict(ws, line) == ("pass", None)
    assert git_guard.evaluate("ls", str(ws), credential_problem) == ("pass", None)
    assert git_guard.evaluate("gh pr view 1", str(ws), credential_problem) == ("pass", None)
    assert git_guard.evaluate("gh pr merge 1", str(ws), credential_problem) == ("pass", None)


def test_add_explicit_files_only(ws):
    (ws / "c.txt").write_text("c")
    assert verdict(ws, "add -- c.txt") == ("allow", None)
    assert verdict(ws, "add -- c.txt b.txt") == ("allow", None)
    for line in ("add -A", "add .", "add -- .", "add -- '*.txt'", "add -u", "add c.txt", "add -- ../x", "add -- /etc/hosts",
                 "add -- ':!c.txt'", "add -f -- c.txt", "add -- -p", "add --"):
        assert verdict(ws, line)[0] == "deny", line


def test_add_refuses_directories_guard_files_and_credentials(ws):
    (ws / "d").mkdir()
    (ws / ".claude/hooks").mkdir(parents=True)
    (ws / ".claude/hooks/x.py").write_text("x")
    (ws / ".env.prod").write_text("x")
    (ws / "link").symlink_to("/etc")
    for name in ("d", ".claude/hooks/x.py", ".env.prod", "link/hosts", "Makefile", ".github/workflows/ci.yml", ".githooks/pre-commit", ".gitmodules"):
        assert verdict(ws, f"add -- {name}")[0] == "deny", name


def test_commit_checks_the_staged_set(ws):
    assert verdict(ws, "commit -m x")[0] == "deny"  # nothing staged
    (ws / "c.txt").write_text("c")
    git(ws, "add", "c.txt")
    assert verdict(ws, "commit -m 'feat: x' -m 'Co-Authored-By: A'") == ("allow", None)
    for line in ("commit --amend -m x", "commit -a -m x", "commit -am x", "commit -n -m x", "commit --no-verify -m x",
                 "commit -m x --author=a", "commit -F f", "commit", "commit -m", "commit -m ''", "commit --allow-empty -m x",
                 "commit -c x -m y", "commit --date=2020-01-01 -m x"):
        assert verdict(ws, line)[0] == "deny", line


@pytest.mark.parametrize("name", [".claude/hooks/x.py", ".env.prod", "Makefile", ".github/workflows/ci.yml", ".githooks/pre-push", "sub/Makefile", ".gitmodules"])
def test_commit_refuses_protected_staged_paths(ws, name):
    path = ws / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")
    git(ws, "add", "-f", name)
    assert verdict(ws, "commit -m x")[0] == "deny"


def test_commit_refuses_dirty_hook_paths_and_hooks(ws):
    (ws / "c.txt").write_text("c")
    git(ws, "add", "c.txt")
    (ws / ".githooks").mkdir()
    (ws / ".githooks/pre-commit").write_text("x")  # untracked
    assert "not clean" in verdict(ws, "commit -m x")[1]
    (ws / ".githooks/pre-commit").unlink()
    (ws / ".git/hooks/pre-commit").write_text("#!/bin/sh\n")
    assert ".git/hooks" in verdict(ws, "commit -m x")[1]


def test_committed_githooks_path_ignores_git_hooks_dir(ws):
    (ws / ".githooks").mkdir()
    (ws / ".githooks/pre-commit").write_text("#!/bin/sh\n")
    git(ws, "add", "-f", ".githooks/pre-commit")
    git(ws, "commit", "-m", "chore: add hooks")
    git(ws, "config", "core.hooksPath", ".githooks")
    (ws / "c.txt").write_text("c")
    git(ws, "add", "c.txt")
    assert verdict(ws, "commit -m x") == ("allow", None)
    (ws / ".git/hooks/pre-commit").write_text("#!/bin/sh\n")  # not run by git while hooksPath is set
    assert verdict(ws, "commit -m x") == ("allow", None)
    (ws / ".githooks/pre-commit").write_text("#!/bin/sh\necho changed\n")
    assert "not clean" in verdict(ws, "commit -m x")[1]


def test_switch(ws):
    for line in ("switch -c feat/new", "switch main", "switch feat/x", "switch docs/y-z"):
        assert verdict(ws, line) == ("allow", None), line
    for line in ("switch -c main", "switch -c Feat/x", "switch -c wip", "switch -f main", "switch --detach", "switch -c feat/x HEAD~1",
                 "switch -c feat/..", "switch -c feat/a.lock", "switch HEAD", "switch -C feat/x"):
        assert verdict(ws, line)[0] == "deny", line


def test_fetch_and_pull(ws):
    assert verdict(ws, "fetch") == ("allow", None)
    assert verdict(ws, "fetch origin") == ("allow", None)
    for line in ("fetch --all", "fetch origin main", "fetch --upload-pack=x", "fetch https://example.com/x.git"):
        assert verdict(ws, line)[0] == "deny", line
    assert verdict(ws, "pull --ff-only") == ("allow", None)
    assert verdict(ws, "pull --ff-only origin main") == ("allow", None)
    for line in ("pull", "pull --rebase", "pull --ff-only origin feat/x", "pull --ff-only upstream main", "pull --no-ff"):
        assert verdict(ws, line)[0] == "deny", line
    (ws / "a.txt").write_text("changed")
    assert "clean" in verdict(ws, "pull --ff-only")[1]


def test_push_asks_and_lists_the_outgoing_files(ws):
    kind, reason = verdict(ws, PUSH)
    assert kind == "ask" and "feat/x" in reason and "b.txt" in reason and "1 commits" in reason
    assert verdict(ws, "push origin refs/heads/feat/x:refs/heads/feat/x")[0] == "ask"


@pytest.mark.parametrize("line", [
    "push origin feat/x", "push -u origin feat/x", "push", "push -u", "push origin",
    "push origin refs/heads/main:refs/heads/main", "push origin refs/heads/feat/x:refs/heads/main",
    "push origin +refs/heads/feat/x:refs/heads/feat/x", "push origin :refs/heads/feat/x",
    "push --force origin refs/heads/feat/x:refs/heads/feat/x", "push -f origin refs/heads/feat/x:refs/heads/feat/x",
    "push --delete origin feat/x", "push --all origin", "push --tags origin", "push --mirror origin",
    "push upstream refs/heads/feat/x:refs/heads/feat/x", "push https://github.com/mrturo-pf/x.git refs/heads/feat/x:refs/heads/feat/x",
    "push origin refs/heads/wip:refs/heads/wip", "push origin refs/heads/Feat/x:refs/heads/Feat/x", "push origin heads/main",
    "push origin HEAD", "push origin refs/tags/v1:refs/tags/v1", "push --no-verify origin refs/heads/feat/x:refs/heads/feat/x",
    "push --receive-pack=x origin refs/heads/feat/x:refs/heads/feat/x", "push --exec=x origin refs/heads/feat/x:refs/heads/feat/x",
    "push origin refs/heads/feat/x:refs/heads/feat/x extra", "push -u -u origin refs/heads/feat/x:refs/heads/feat/x",
])
def test_push_refusals(ws, line):
    assert verdict(ws, line)[0] == "deny", line


def test_push_refuses_protected_paths_in_the_outgoing_diff(ws):
    (ws / ".github/workflows").mkdir(parents=True)
    (ws / ".github/workflows/ci.yml").write_text("x")
    git(ws, "add", ".github/workflows/ci.yml")
    git(ws, "commit", "-q", "-m", "ci")
    assert "workflow" in verdict(ws, PUSH)[1]


def test_push_needs_origin_main_and_the_branch(ws):
    git(ws, "update-ref", "-d", "refs/remotes/origin/main")
    assert "outgoing commits" in verdict(ws, PUSH)[1]


@pytest.mark.parametrize("config", [
    ("remote.origin.pushurl", "https://example.com/x.git"),
    ("remote.origin.push", "refs/heads/feat/x:refs/heads/main"),
    ("url.https://example.com/.pushInsteadOf", "https://github.com/"),
    ("url.https://example.com/.insteadOf", "https://github.com/"),
    ("remote.origin.url", "https://example.com/x.git"),
])
def test_push_refuses_remote_rewriting_config(ws, config):
    git(ws, "config", *config)
    assert verdict(ws, PUSH)[0] == "deny"


def test_repository_must_be_an_absolute_top_level_inside_the_workspace(ws, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    git(other, "init", "-q")
    (ws / "sub").mkdir()
    for line in (f"git add -- a.txt", "git -C . add -- a.txt", "git -C sub add -- a.txt", f"git -C {ws}/sub add -- a.txt",
                 f"git -C {other} add -- a.txt", f"git -C {ws}/.. add -- a.txt", "git --no-pager commit -m x",
                 f"git -c core.hooksPath=/x -C {ws} commit -m x", f"git --git-dir={ws}/.git commit -m x",
                 f"git -C {ws} -C {ws} add -- a.txt"):
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line
    assert git_guard.evaluate("git add -- a.txt", "", credential_problem)[0] == "deny"
    assert git_guard.evaluate(f"git -C {ws} add -- a.txt", "", credential_problem)[0] == "deny"


def test_a_write_must_be_the_whole_line(ws):
    (ws / "c.txt").write_text("c")
    for line in (f"git -C {ws} add -- c.txt && git -C {ws} commit -m x", f"git -C {ws} add -- c.txt; ls", f"ls | git -C {ws} add -- c.txt",
                 f"git -C {ws} add -- c.txt > out", f"git -C {ws} add -- c.txt 2>&1", f"git -C {ws} add -- c.txt &"):
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line


def test_gh_pr_create(ws):
    unset = "unset HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY http_proxy https_proxy all_proxy no_proxy SSL_CERT_FILE _SSL_CERT_FILE"
    for line in (GH, GH + " --draft", f"{unset} && {GH}", GH.replace("--title t", "--title 'feat: x'"),
                 "gh pr create --repo=mrturo-pf/pf-db --head=fix/a.b_c --base=main --title=t --body=b".replace("a.b_c", "a-b")):
        kind, reason = git_guard.evaluate(line, str(ws), credential_problem)
        assert kind == "ask" and "pull request" in reason, line
    for line in (GH.replace("--head feat/x", "--head main"), GH.replace("--head feat/x", "--head Feat/x"), GH.replace("--head feat/x", "--head wip"),
                 GH.replace("--base main", "--base dev"), GH.replace("mrturo-pf/pf-base", "other/pf-base"), GH + " --web", GH + " -d",
                 GH.replace("--body b", "--body '@someone'"), GH + " --title again", "gh pr create", f"unset FOO && {GH}",
                 f"{GH} && ls", f"echo x | {GH}", f"{GH} > out", f"cd x && {GH}", f"unset HTTP_PROXY ; {GH}"):
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line


RUN = "gh run list --repo mrturo-pf/pf-base --json status,conclusion,databaseId --limit 20"


def test_gh_run_list(ws):
    unset = "unset HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY http_proxy https_proxy all_proxy no_proxy SSL_CERT_FILE _SSL_CERT_FILE"
    for line in (RUN, f"{unset} && {RUN}", RUN + " --branch docs/imp-054-x --status in_progress", RUN.replace("--limit 20", "--limit=50"),
                 "gh run list --repo=mrturo-pf/pf-db --json=status"):
        assert git_guard.evaluate(line, str(ws), credential_problem) == ("allow", None), line
    for line in ("gh run list --repo mrturo-pf/pf-base", "gh run list --json status", RUN.replace("status,", "displayTitle,"), RUN.replace("status,", "workflowName,"), RUN.replace("status,", "headBranch,"),
                 RUN.replace("status,", "status,,"), RUN + " --jq .", RUN + " -q .", RUN + " --template x", RUN + " --web", RUN + " -L 3",
                 RUN.replace("--limit 20", "--limit 51"), RUN.replace("--limit 20", "--limit 0"), RUN.replace("--limit 20", "--limit x"),
                 RUN + " --limit 3", RUN + " --status bogus", RUN + " --branch ../x", RUN + " --branch '--json'", RUN + " --workflow ci",
                 RUN.replace("mrturo-pf/pf-base", "other/pf-base"), f"{RUN} && ls", f"echo x | {RUN}", f"{RUN} > out", f"cd x && {RUN}",
                 f"unset FOO && {RUN}", f"unset HTTP_PROXY ; {RUN}", "gh run list --repo mrturo-pf/pf-base --json --limit 5"):
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line
    # the neighbours stay outside the allowlist: they fall through to the read-only rules, which refuse gh
    for line in ("gh run view 1 --repo mrturo-pf/pf-base", "gh run watch 1", "gh run cancel 1", "gh run rerun 1"):
        assert git_guard.evaluate(line, str(ws), credential_problem) == ("pass", None), line


# End to end through readonly_bash.main with the agent type, as the session-wide hook sees it.
def run_hook(root, command, agent_type="pf-agt-git", permission_mode=None):
    payload = {"agent_id": "a", "agent_type": agent_type, "tool_input": {"command": command}}
    if permission_mode is not None:
        payload["permission_mode"] = permission_mode
    env = {"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(root), "HOME": str(root.parent)}
    return subprocess.run([sys.executable, "-I", str(HOOK)], input=json.dumps(payload), capture_output=True, text=True, env=env)


def test_pf_git_end_to_end(ws):
    (ws / "c.txt").write_text("c")
    allowed = run_hook(ws, f"git -C {ws} add -- c.txt")
    assert allowed.returncode == 0 and allowed.stdout == ""  # never an explicit "allow" decision
    asked = run_hook(ws, f"git -C {ws} {PUSH}")
    decision = json.loads(asked.stdout)["hookSpecificOutput"]
    assert asked.returncode == 0 and decision["permissionDecision"] == "ask" and decision["hookEventName"] == "PreToolUse"
    assert run_hook(ws, f"git -C {ws} push --force origin feat/x").returncode == 2
    assert run_hook(ws, "touch /tmp/pf-sandbox-probe").returncode == 2
    assert run_hook(ws, f"git -C {ws} log --oneline").returncode == 0
    for line in ("checkout -b feat/y", "checkout -- a.txt", "restore a.txt", "rm a.txt", "mv a.txt z", "merge feat/x", "rebase main",
                 "reset --hard", "branch -D feat/x", "branch feat/y", "tag v1", "stash", "clean -fd", "cherry-pick abc", "revert abc",
                 "config user.name x", "remote set-url origin x", "gc"):
        assert run_hook(ws, f"git -C {ws} {line}").returncode == 2, line  # not a write form: the read-only rules refuse it
    assert run_hook(ws, f"git -C {ws} add -- $HOME").returncode == 2  # first-stage screen
    assert run_hook(ws, f"git -C {ws} add -- `id`").returncode == 2


@pytest.mark.parametrize("agent_type", ["general-purpose", "Explore", "pf-agt-code-explorer", "pf-agt-cloud-auditor", "pf-agt-diff-reviewer", "unknown-agent"])
def test_no_other_agent_reaches_the_write_forms(ws, agent_type):
    (ws / "c.txt").write_text("c")
    for line in (f"git -C {ws} add -- c.txt", f"git -C {ws} {PUSH}", GH, f"git -C {ws} commit -m x"):
        assert run_hook(ws, line, agent_type).returncode == 2, (agent_type, line)


def test_pf_coder_is_left_to_its_own_hook(ws):
    assert run_hook(ws, f"git -C {ws} commit -m x", "pf-agt-coder").returncode == 0  # coder_guard decides (and refuses it)


def test_a_broken_git_guard_blocks_pf_git_only(ws, tmp_path):
    copy = tmp_path / "hooks"
    copy.mkdir()
    for name in ("readonly_bash.py", "hook_shell.py"):
        (copy / name).write_text((HOOKS / name).read_text())
    (copy / "git_guard.py").write_text("raise RuntimeError('boom')\n")
    payload = {"agent_id": "a", "agent_type": "pf-agt-git", "tool_input": {"command": f"git -C {ws} add -- a.txt"}}
    env = {"PATH": os.environ["PATH"], "CLAUDE_PROJECT_DIR": str(ws)}
    done = subprocess.run([sys.executable, "-I", str(copy / "readonly_bash.py")], input=json.dumps(payload), capture_output=True, text=True, env=env)
    assert done.returncode == 2 and "internal error" in done.stderr
    payload["agent_type"] = "pf-agt-code-explorer"
    payload["tool_input"]["command"] = "ls"
    done = subprocess.run([sys.executable, "-I", str(copy / "readonly_bash.py")], input=json.dumps(payload), capture_output=True, text=True, env=env)
    assert done.returncode == 0


# Findings of the security review of the implementation.
def test_a_hash_inside_a_word_cannot_hide_the_rest_of_the_line(ws):
    # shlex treats `#` as a comment character; the shell does not, so `fetch origin#; <anything>` ran the rest unseen.
    for line in (f"git -C {ws} fetch origin#; git push --force origin main", f"git -C {ws} commit -m 'x#y'; ls",
                 f"{GH}#; gh pr merge 1"):
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line
    assert run_hook(ws, f"git -C {ws} fetch origin#; git push --force origin main").returncode == 2
    assert run_hook(ws, "ls a#; rm -rf x", "pf-agt-code-explorer").returncode == 2
    assert run_hook(ws, "cat a#; touch b", "general-purpose").returncode == 2


def test_push_checks_every_outgoing_commit_not_the_net_diff(ws):
    (ws / ".env.prod").write_text("secret")
    git(ws, "add", "-f", ".env.prod")
    git(ws, "commit", "-q", "-m", "oops")
    git(ws, "rm", "-q", ".env.prod")
    git(ws, "commit", "-q", "-m", "remove it")
    assert verdict(ws, PUSH)[0] == "deny"


@pytest.mark.parametrize("name", [".github/actions/x/action.yml", "rules/common.mk", ".gitattributes", "prod key.pem", "my .env"])
def test_more_protected_names(ws, name):
    path = ws / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("x")
    assert verdict(ws, f"add -- '{name}'")[0] == "deny", name


def test_add_normalizes_paths_before_matching(ws):
    for name in ("./.github/workflows/ci.yml", ".github//workflows/x.yml", "scripts/./quality/x.py", "./Makefile"):
        assert verdict(ws, f"add -- '{name}'")[0] == "deny", name


def test_protected_paths_use_the_resolved_workspace_root(ws, tmp_path):
    link = tmp_path / "pf-link"
    link.symlink_to(ws)
    (ws / "scripts").mkdir()
    (ws / "scripts/sync-agents.py").write_text("x")
    (ws / ".agents/roles").mkdir(parents=True)
    (ws / ".agents/roles/pf-agt-git.md").write_text("x")
    for name in ("scripts/sync-agents.py", ".agents/roles/pf-agt-git.md", ".claude/hooks/json/__init__.py"):
        assert git_guard.guard_path(name, str(ws), str(link)), name


def test_fetch_and_pull_check_the_remote(ws):
    git(ws, "remote", "add", "other", "https://example.com/x.git")
    assert verdict(ws, "fetch")[0] == "deny" and verdict(ws, "pull --ff-only")[0] == "deny"
    git(ws, "remote", "remove", "other")
    git(ws, "config", "remote.origin.url", "https://example.com/x.git")
    assert verdict(ws, "fetch")[0] == "deny" and verdict(ws, "pull --ff-only")[0] == "deny"


def test_hooks_path_and_shared_hook_scripts_must_be_clean(ws):
    (ws / "c.txt").write_text("c")
    git(ws, "add", "c.txt")
    git(ws, "config", "core.hooksPath", "/tmp/elsewhere")
    assert "hooksPath" in verdict(ws, "commit -m x")[1]
    git(ws, "config", "core.hooksPath", ".githooks")
    assert verdict(ws, "commit -m x") == ("allow", None)
    # a module repository: the workspace scripts/quality it runs is outside its own status
    module = ws / "modules/m"
    module.mkdir(parents=True)
    git(module, "init", "-q", "-b", "main")
    (module / "m.txt").write_text("m")
    git(module, "add", "m.txt")
    assert git_guard.evaluate(f"git -C {module} commit -m x", str(ws), credential_problem) == ("allow", None)
    git(ws, "add", "-f", "c.txt")
    (ws / "scripts/quality").mkdir(parents=True)
    (ws / "scripts/quality/check.py").write_text("planted")
    assert "shared hook scripts" in git_guard.evaluate(f"git -C {module} commit -m x", str(ws), credential_problem)[1]


def test_the_pull_request_prompt_names_what_is_really_commanded(ws):
    line = "gh pr create --repo mrturo-pf/pf-base --head feat/x --base main --title '--repo=mrturo-pf/decoy' --body b"
    kind, reason = git_guard.evaluate(line, str(ws), credential_problem)
    assert kind == "ask" and "pf-base" in reason and "decoy" not in reason and "NOT a draft" in reason
    assert "(draft)" in git_guard.evaluate(line + " --draft", str(ws), credential_problem)[1]


def test_file_names_in_the_prompt_cannot_forge_lines(ws):
    (ws / "x\ny.txt").write_text("x")
    git(ws, "add", "x\ny.txt")
    git(ws, "commit", "-q", "-m", "odd name")
    kind, reason = verdict(ws, PUSH)
    assert kind == "ask" and "\n" not in reason


def test_adapters_run_their_hooks_isolated_and_pf_git_cannot_write_files():
    import re
    agents = HOOKS.parent / "agents"
    for path in sorted(agents.glob("*.md")):
        text = path.read_text()
        for command in re.findall(r"command: (.*)", text):
            assert command.startswith("python3 -I "), (path.name, command)
    tools = re.search(r"^tools:\s*(.*)$", (agents / "pf-agt-git.md").read_text(), re.M).group(1)
    assert not set(re.findall(r"\w+", tools)) & {"Edit", "Write", "MultiEdit", "NotebookEdit", "Agent"}


def test_symlinks_and_the_runner_sibling_are_not_repositories_for_writes(ws, tmp_path):
    runner = tmp_path / "gcp-scheduler-runner"
    runner.mkdir()
    git(runner, "init", "-q")
    (ws / "link").symlink_to(runner)
    for target in (runner, ws / "link"):
        assert git_guard.evaluate(f"git -C {target} add -- a.txt", str(ws), credential_problem)[0] == "deny", target


def test_switch_pull_and_fetch_also_need_clean_hook_paths(ws):
    (ws / ".githooks").mkdir()
    (ws / ".githooks/post-checkout").write_text("#!/bin/sh\n")  # untracked: would run on switch
    for line in ("switch -c feat/new", "switch main", "fetch", "pull --ff-only"):
        assert "not clean" in verdict(ws, line)[1], line


def test_agents_files_and_odd_origin_urls_are_refused(ws):
    (ws / ".agents/shared").mkdir(parents=True)
    (ws / ".agents/shared/x.md").write_text("x")
    assert verdict(ws, "add -- .agents/shared/x.md")[0] == "deny"
    git(ws, "config", "remote.origin.url", "https://github.com/mrturo-pf/..")
    assert verdict(ws, "fetch")[0] == "deny"


def test_shared_hook_scripts_outside_a_repository_are_refused(ws):
    (ws / "c.txt").write_text("c")
    git(ws, "add", "c.txt")
    module = ws / "modules/pf-svc-common/make"
    module.mkdir(parents=True)  # a make/ directory with no repository around it
    assert "not in a git repository" in verdict(ws, "commit -m x")[1]


def test_gh_run_list_end_to_end(ws):
    allowed = run_hook(ws, RUN)
    assert allowed.returncode == 0 and allowed.stdout.strip() == "", allowed.stderr
    assert run_hook(ws, RUN + " --jq .").returncode != 0
    for neighbour in ("gh run view 1 --repo mrturo-pf/pf-base", "gh run cancel 1 --repo mrturo-pf/pf-base"):
        assert run_hook(ws, neighbour).returncode != 0, neighbour
    assert run_hook(ws, RUN, agent_type="pf-agt-code-explorer").returncode != 0


ISSUE = "gh issue {} --repo mrturo-pf/pf-base"


def test_gh_issue_allowed_shapes_ask(ws):
    unset = "unset HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY http_proxy https_proxy all_proxy no_proxy SSL_CERT_FILE _SSL_CERT_FILE"
    base = ISSUE.format
    for line, verb in (
        (base("create") + " --title 't' --body 'b' --label improvement,probe --milestone M1", "create"),
        (base("create") + " --title=t --body=b", "create"),
        (base("edit 130") + " --add-label bug --remove-label probe", "edit"),
        (base("edit 130") + " --title t2", "edit"),
        (base("edit 130") + " --remove-milestone", "edit"),
        (base("comment 130") + " --body 'hello'", "comment"),
        (base("close 130") + " --reason 'not planned' --comment done", "close"),
        (base("close 130") + " --reason completed", "close"),
        (base("close 130"), "close"),
        (base("reopen 130") + " --comment back", "reopen"),
        (base("pin 130"), "pin"), (base("unpin 130"), "unpin"),
        (base("lock 130") + " --reason resolved", "lock"), (base("lock 130"), "lock"), (base("unlock 130"), "unlock"),
        (f"{unset} && " + base("pin 1"), "pin"),
    ):
        kind, reason = git_guard.evaluate(line, str(ws), credential_problem)
        assert kind == "ask" and verb in reason and "mrturo-pf/pf-base" in reason, line


def test_gh_issue_prompt_shows_title_body_and_labels(ws):
    line = ISSUE.format("create") + " --title 'My title' --body 'My body' --label bug"
    reason = git_guard.evaluate(line, str(ws), credential_problem)[1]
    assert all(text in reason for text in ("My title", "My body", "bug", "a new issue"))
    assert "#130" in git_guard.evaluate(ISSUE.format("pin 130"), str(ws), credential_problem)[1]


def test_gh_issue_refusals(ws):
    base = ISSUE.format
    long_line = "x" * 257
    for line in (
        "gh issue create --title t --body b", base("create") + " --title t", base("create") + " --title t --body b --title u",
        base("create") + " --title t --body b --label nope", base("create") + " --title t --body b --label bug,nope",
        base("create") + " --title t --body b --label ''", base("create") + " --title t --body b --assignee x",
        base("create") + " --title t --body b --project p", base("create") + " --title t --body b --web",
        base("create") + " --title t --body b --template x", base("create") + " --title t --body b --body-file -",
        base("create") + " --title t --body b --recover x", base("create") + " --title t --body b -R x/y",
        base("create") + f" --title '{long_line}' --body b", base("create") + " --title t --body " + repr("x" * 2001),
        base("create") + " --title '' --body b", base("create") + " --title t --body '@someone'",
        base("create") + " --title t --body 'a\nb'", base("create") + " --title t --body b --milestone '@x'",
        base("edit 130"), base("edit 130") + " --assignee x", base("edit 130") + " --add-project p", base("edit 130") + " --milestone M --remove-milestone",
        base("edit 130") + " --remove-milestone=x", base("edit") + " --title t", base("edit #130") + " --title t",
        base("edit https://github.com/mrturo-pf/pf-base/issues/130") + " --title t", base("edit 1 2") + " --title t",
        base("edit 0130") + " --title t", base("edit 12345678") + " --title t", base("edit 130") + " -t x",
        base("comment 130"), base("comment 130") + " --delete-last", base("comment 130") + " --edit-last --body b",
        base("comment 130") + " --body-file -", base("comment 130") + " --body b --yes", base("comment 130") + " --body b --create-if-none",
        base("comment 1") + " --body ~", base("comment 1") + " --body '~/x'", base("comment 1") + " --body '*'", base("comment 1") + " --body 'a\u202eb'",
        base("close 130") + " --comment '@x'", base("close 130") + " --comment " + repr("x" * 2001), base("edit 1") + " --milestone " + repr("x" * 257),
        base("close 130") + " --remove-milestone", base("lock 130") + " --reason bogus", base("close 130") + " --reason bogus", base("close 130") + " --reason 'not planned' --reason completed",
        base("lock 130") + " --reason completed", base("pin 130") + " --comment x", base("unlock 130 131"),
        "gh issue create --repo mrturo-pf/pf-db --title t --body b", "gh issue pin 130 --repo mrturo-pf/pf-base2",
        "gh issue pin 130 --repo pf-base", "gh issue pin 130 --repo=other/pf-base", "gh issue pin 130 --repo mrturo-pf/pf-base --repo mrturo-pf/pf-base",
        "gh issue pin 130",
        base("delete 130"), base("delete 130") + " --yes", base("transfer 130 mrturo-pf/pf-db"), base("view 130"), base("list"), base("status"),
        base("develop 130"), "gh issue", "gh issue --repo mrturo-pf/pf-base",
        base("pin 130") + " && ls", f"echo x | {base('pin 130')}", f"{base('pin 130')} > out", f"cd x && {base('pin 130')}",
        f"unset FOO && {base('pin 130')}", f"unset HTTP_PROXY ; {base('pin 130')}", f"{base('pin 130')} ; {base('pin 131')}",
    ):
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line


def test_gh_issue_lock_reasons_and_milestone_rules(ws):
    for reason in ("off_topic", "resolved", "spam", "too_heated"):
        assert git_guard.evaluate(ISSUE.format("lock 1") + f" --reason {reason}", str(ws), credential_problem)[0] == "ask"
    assert git_guard.evaluate(ISSUE.format("edit 1") + " --milestone " + "x" * 256, str(ws), credential_problem)[0] == "ask"


def test_gh_issue_neighbours_stay_refused(ws):
    for line in ("gh issue-x create", "gh pr comment 1 --body b", "gh label create x"):
        assert git_guard.evaluate(line, str(ws), credential_problem) == ("pass", None), line
    assert git_guard.evaluate("gh api repos/mrturo-pf/pf-base/issues -X POST", str(ws), credential_problem)[0] == "deny"


def test_gh_issue_end_to_end(ws):
    asked = run_hook(ws, ISSUE.format("create") + " --title t --body b")
    decision = json.loads(asked.stdout)["hookSpecificOutput"]
    assert asked.returncode == 0 and decision["permissionDecision"] == "ask"
    assert run_hook(ws, ISSUE.format("delete 1")).returncode == 2
    assert run_hook(ws, ISSUE.format("view 1")).returncode == 2
    assert run_hook(ws, ISSUE.format("pin 1"), agent_type="pf-agt-code-explorer").returncode == 2


# IMP-062: `gh project item-edit` sets the Status of one item, by issue URL and option name.
PROJECT_OPTIONS = ["Planned", "Investigating", "Designed", "Approved", "In Progress", "Blocked", "Validated", "Released", "Superseded", "Closed"]
PROJECT_URL = "https://github.com/mrturo-pf/pf-base/issues/147"
PROJECT_UNSET = "unset HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY http_proxy https_proxy all_proxy no_proxy SSL_CERT_FILE _SSL_CERT_FILE"


def project_line(url=PROJECT_URL, value="Released"):
    return f'gh project item-edit 1 --owner mrturo-pf --url {url} --field Status --value "{value}"'


@pytest.mark.parametrize("option", PROJECT_OPTIONS)
def test_gh_project_item_edit_asks_for_each_option(ws, option):
    for line in (project_line(value=option), f"{PROJECT_UNSET} && " + project_line(value=option)):
        kind, reason = git_guard.evaluate(line, str(ws), credential_problem)
        assert kind == "ask" and PROJECT_URL in reason and option in reason and "Status" in reason, line


def test_gh_project_item_edit_accepts_an_unquoted_single_word_value(ws):
    line = f"gh project item-edit 1 --owner mrturo-pf --url {PROJECT_URL} --field Status --value Released"
    assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "ask"


def test_gh_project_item_edit_refuses_other_shapes(ws):
    ok = project_line()
    refused = [
        ok.replace("item-edit 1", "item-edit 2"), ok.replace("item-edit 1", "item-edit"), ok.replace("--owner mrturo-pf", "--owner other"),
        ok.replace("--owner mrturo-pf", "--owner @me"), ok.replace("--field Status", "--field 'Queue rank'"), ok.replace("--field Status", "--field status"),
        ok.replace("--field Status", "--field Status --field Status"), ok.replace("--owner mrturo-pf", "--owner=mrturo-pf"),
        ok.replace("--url ", "--url="), ok.replace("--field Status", "--field=Status"), ok.replace('--value "Released"', "--value=Released"),
        ok + " --url " + PROJECT_URL, ok + " --owner mrturo-pf", ok + " --value Closed",
        ok.replace(" --owner mrturo-pf", ""), ok.replace(f" --url {PROJECT_URL}", ""), ok.replace(" --field Status", ""), ok.replace(' --value "Released"', ""),
        "gh project item-edit 1 --owner mrturo-pf --url " + PROJECT_URL + " --field Status --value 'In Progress' extra",
        ok.replace('"Released"', "released"), ok.replace('"Released"', "RELEASED"), ok.replace('"Released"', "Done"), ok.replace('"Released"', '""'),
        ok.replace('"Released"', "In Progress"), ok.replace('"Released"', '"In  Progress"'), ok.replace('"Released"', '"In Progress "'), ok.replace('"Released"', "'Released;ls'"),
        ok + " --clear", ok + " --id PVTI_x", ok + " --project-id PVT_x", ok + " --field-id PVTSSF_x", ok + " --single-select-option-id x",
        ok + " --text t", ok + " --number 1", ok + " --date 2026-01-01", ok + " --iteration-id x", ok + " --title t", ok + " --body b",
        ok + " --format json", ok + " --jq .", ok + " --template x", ok + " -q .", ok + " -t x", ok + " -f x",
        "gh project item-edit --id PVTI_x --field-id PVTSSF_x --project-id PVT_x --single-select-option-id x",
        ok + " && ls", f"echo x | {ok}", f"{ok} > out", f"cd x && {ok}", f"unset FOO && {ok}", f"{ok} ; {ok}", f"{ok} $(id)", f"{ok} `id`",
    ]
    for verb in ("item-delete", "item-archive", "item-add", "item-create", "field-create", "field-delete", "field-list", "edit", "delete", "close", "copy", "link", "unlink", "list", "view", "item-list", "create", "mark-template"):
        refused.append(f"gh project {verb} 1 --owner mrturo-pf")
    refused += ["gh project", "gh project --owner mrturo-pf"]
    for line in refused:
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line


@pytest.mark.parametrize("url", [
    "http://github.com/mrturo-pf/pf-base/issues/147", "HTTPS://github.com/mrturo-pf/pf-base/issues/147", "https://GitHub.com/mrturo-pf/pf-base/issues/147",
    "https://www.github.com/mrturo-pf/pf-base/issues/147", "https://github.com/other/pf-base/issues/147", "https://github.com/MRTURO-PF/pf-base/issues/147",
    "https://github.com/mrturo-pf//issues/147", "https://github.com/mrturo-pf/./issues/147", "https://github.com/mrturo-pf/../issues/147",
    "https://github.com/mrturo-pf/-x/issues/147", "https://github.com/mrturo-pf/.x/issues/147", "https://github.com/mrturo-pf/pf-base.git/issues/147",
    "https://github.com/mrturo-pf/pf base/issues/147", "https://github.com/mrturo-pf/pf-base/pull/147", "https://github.com/mrturo-pf/pf-base/issues/0",
    "https://github.com/mrturo-pf/pf-base/issues/0147", "https://github.com/mrturo-pf/pf-base/issues/12345678", "https://github.com/mrturo-pf/pf-base/issues/147/",
    "https://github.com/mrturo-pf/pf-base/issues/147?x=1", "https://github.com/mrturo-pf/pf-base/issues/147#c", "https://github.com/mrturo-pf/pf-base/issues/147/x",
    "https://github.com/mrturo-pf/pf-base/issues/", "https://github.com/mrturo-pf/pf-base/issues/abc", "https://github.com/orgs/mrturo-pf/projects/1",
    "https://github.com/mrturo-pf/pf-base", "github.com/mrturo-pf/pf-base/issues/147", "147", "",
])
def test_gh_project_item_edit_refuses_a_bad_issue_url(ws, url):
    assert git_guard.evaluate(project_line(url=url), str(ws), credential_problem)[0] == "deny", url


@pytest.mark.parametrize("url", [
    "https://github.com/mrturo-pf/pf-db/issues/1", "https://github.com/mrturo-pf/pf-svc-common/issues/9999999", "https://github.com/mrturo-pf/a.b_c-d/issues/20",
])
def test_gh_project_item_edit_accepts_any_repository_of_the_organization(ws, url):
    assert git_guard.evaluate(project_line(url=url), str(ws), credential_problem)[0] == "ask", url


def test_gh_project_neighbours_stay_unreached(ws):
    for line in ("gh projects item-edit 1", "gh project-x item-edit 1", "gh pr edit 1 --add-project p"):
        assert git_guard.evaluate(line, str(ws), credential_problem) == ("pass", None), line
    assert git_guard.evaluate("gh api graphql -f query=x", str(ws), credential_problem)[0] == "deny"


def test_gh_project_item_edit_end_to_end(ws):
    asked = run_hook(ws, project_line())
    decision = json.loads(asked.stdout)["hookSpecificOutput"]
    assert asked.returncode == 0 and decision["permissionDecision"] == "ask" and PROJECT_URL in decision["permissionDecisionReason"]
    assert run_hook(ws, project_line() + " --clear").returncode == 2
    assert run_hook(ws, "gh project item-delete 1 --owner mrturo-pf").returncode == 2
    assert run_hook(ws, project_line(), agent_type="pf-agt-code-explorer").returncode == 2


# IMP-065: `gh project item-add` adds one pf-base Issue to Project 1, and `item-edit --field "Queue rank" --number N` sets its rank.
RANK_URL = "https://github.com/mrturo-pf/pf-base/issues/152"


def add_line(url=RANK_URL):
    return f"gh project item-add 1 --owner mrturo-pf --url {url}"


def rank_line(url=RANK_URL, number="42"):
    return f'gh project item-edit 1 --owner mrturo-pf --url {url} --field "Queue rank" --number {number}'


def test_gh_project_item_add_asks_and_names_the_action_and_url(ws):
    for line in (add_line(), f"{PROJECT_UNSET} && " + add_line()):
        kind, reason = git_guard.evaluate(line, str(ws), credential_problem)
        assert kind == "ask" and RANK_URL in reason and "add" in reason and "project 1" in reason, line


@pytest.mark.parametrize("number", ["1", "7", "42", "99", "100", "999"])
def test_gh_project_queue_rank_asks_and_names_the_rank_and_url(ws, number):
    for line in (rank_line(number=number), f"{PROJECT_UNSET} && " + rank_line(number=number)):
        kind, reason = git_guard.evaluate(line, str(ws), credential_problem)
        assert kind == "ask" and RANK_URL in reason and f"Queue rank to {number}" in reason, line


def test_gh_project_queue_rank_accepts_an_unquoted_single_quoted_or_flag_reordered_form(ws):
    for line in (
        f"gh project item-edit 1 --owner mrturo-pf --url {RANK_URL} --field 'Queue rank' --number 5",
        f'gh project item-edit 1 --number 5 --field "Queue rank" --url {RANK_URL} --owner mrturo-pf',
    ):
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "ask", line


@pytest.mark.parametrize("number", ["0", "-1", "1.5", "", "01", "007", "1000", "9999", "abc", "1e2", "+5", " 5", "5 ", "0x10", "５", "5;ls", "$(id)", "`id`", "*"])
def test_gh_project_queue_rank_refuses_a_bad_rank(ws, number):
    assert git_guard.evaluate(rank_line(number=repr(number) if number else '""'), str(ws), credential_problem)[0] == "deny", number


def test_gh_project_item_add_refuses_other_shapes(ws):
    ok = add_line()
    refused = [
        ok.replace("item-add 1", "item-add 2"), ok.replace("item-add 1", "item-add"), ok.replace("--owner mrturo-pf", "--owner other"),
        ok.replace("--owner mrturo-pf", "--owner @me"), ok.replace("--owner mrturo-pf", "--owner=mrturo-pf"), ok.replace("--url ", "--url="),
        ok.replace(" --owner mrturo-pf", ""), ok.replace(f" --url {RANK_URL}", ""),  # item-add without --url is refused
        ok + " --url " + RANK_URL, ok + " --owner mrturo-pf",
        ok + " --field Status", ok + " --value Released", ok + " --number 1", ok + ' --field "Queue rank"', ok + " --text t", ok + " --date 2026-01-01",
        ok + " --clear", ok + " --id PVTI_x", ok + " --project-id PVT_x", ok + " --field-id PVTF_x", ok + " --format json", ok + " --jq .", ok + " --template x",
        ok + " -q .", ok + " -t x", ok + " -f x", ok + " extra", ok + " --web",
        ok + " #x", ok + "\x00", ok + " --url\x00",
        ok + " && ls", f"echo x | {ok}", f"{ok} > out", f"cd x && {ok}", f"unset FOO && {ok}", f"{ok} ; {ok}", f"{ok} $(id)", f"{ok} `id`",
    ]
    for line in refused:
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line


def test_gh_project_queue_rank_refuses_other_shapes(ws):
    ok = rank_line()
    refused = [
        ok.replace("item-edit 1", "item-edit 2"), ok.replace("item-edit 1", "item-edit"), ok.replace("--owner mrturo-pf", "--owner other"),
        ok.replace("--owner mrturo-pf", "--owner=mrturo-pf"), ok.replace("--url ", "--url="), ok.replace("--number ", "--number="),
        ok.replace('--field "Queue rank"', '--field="Queue rank"'), ok.replace('"Queue rank"', "Queue rank"),  # unquoted: two words, so an extra argument
        ok.replace('"Queue rank"', '"queue rank"'), ok.replace('"Queue rank"', '"Queue Rank"'), ok.replace('"Queue rank"', '"Queue  rank"'), ok.replace('"Queue rank"', '"Queue rank "'),
        ok.replace('"Queue rank"', "Status"), ok.replace('"Queue rank"', "Priority"), ok.replace('"Queue rank"', "Size"), ok.replace('"Queue rank"', '"Last verified"'),
        ok + " --number 1", ok + " --url " + RANK_URL, ok + " --owner mrturo-pf", ok + ' --field "Queue rank"',
        ok.replace(" --owner mrturo-pf", ""), ok.replace(f" --url {RANK_URL}", ""), ok.replace(' --field "Queue rank"', ""), ok.replace(" --number 42", ""),
        ok + " --value Released", ok + " --text t", ok + " --date 2026-01-01", ok + " --clear", ok + " --id PVTI_x", ok + " --project-id PVT_x",
        ok + " --field-id PVTF_x", ok + " --single-select-option-id x", ok + " --iteration-id x", ok + " --title t", ok + " --body b",
        ok + " --format json", ok + " --jq .", ok + " --template x", ok + " -q .", ok + " -t x", ok + " -f x",
        ok.replace("--number 42", "--value 42"),  # --value on the Queue rank form
        ok.replace("--number 42", "--text 42"), ok.replace("--number 42", "--number 42 --value Released"),
        project_line().replace("--value", "--number").replace('"Released"', "5"),  # --number on the Status form
        project_line() + " --number 5",
        ok + " && ls", f"echo x | {ok}", f"{ok} > out", f"cd x && {ok}", f"unset FOO && {ok}", f"{ok} ; {ok}", f"{ok} $(id)", f"{ok} `id`",
    ]
    for line in refused:
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line


@pytest.mark.parametrize("url", [
    "https://github.com/mrturo-pf/pf-db/issues/1", "https://github.com/mrturo-pf/pf-improvements/issues/1",  # the new forms are pf-base only
    "https://github.com/other/pf-base/issues/152", "https://github.com/mrturo-pf/pf-base/pull/152", "https://github.com/mrturo-pf/pf-base/issues/0",
    "https://github.com/mrturo-pf/pf-base/issues/0152", "https://github.com/mrturo-pf/pf-base/issues/12345678", "https://github.com/mrturo-pf/pf-base/issues/152/",
    "https://github.com/mrturo-pf/pf-base/issues/152?x=1", "https://github.com/mrturo-pf/pf-base/issues/152#c", "https://github.com/mrturo-pf/pf-base/issues/152/x",
    "http://github.com/mrturo-pf/pf-base/issues/152", "HTTPS://github.com/mrturo-pf/pf-base/issues/152", "https://GitHub.com/mrturo-pf/pf-base/issues/152",
    "https://www.github.com/mrturo-pf/pf-base/issues/152", "https://github.com/MRTURO-PF/pf-base/issues/152", "https://github.com/mrturo-pf/PF-BASE/issues/152",
    "https://github.com/mrturo-pf/pf-base.git/issues/152", "https://github.com/mrturo-pf/pf-base/issues/", "https://github.com/mrturo-pf/pf-base/issues/abc",
    "https://github.com/mrturo-pf/pf-base", "https://github.com/orgs/mrturo-pf/projects/1", "github.com/mrturo-pf/pf-base/issues/152", "152", "",
])
def test_gh_project_new_forms_refuse_a_bad_or_foreign_url(ws, url):
    for line in (add_line(url=url or "''"), rank_line(url=url or "''")):
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", (url, line)


def test_gh_project_status_form_keeps_accepting_other_repositories(ws):
    line = project_line(url="https://github.com/mrturo-pf/pf-db/issues/1")
    assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "ask"


def test_gh_project_still_refuses_every_other_verb(ws):
    for verb in ("item-delete", "item-archive", "item-create", "field-create", "field-delete", "field-list", "edit", "delete", "close", "copy", "link", "unlink", "list", "view", "item-list", "create", "mark-template"):
        assert git_guard.evaluate(f"gh project {verb} 1 --owner mrturo-pf --url {RANK_URL}", str(ws), credential_problem)[0] == "deny", verb


def test_gh_project_new_forms_end_to_end(ws):
    for line, needle in ((add_line(), "add"), (rank_line(), "Queue rank to 42")):
        asked = run_hook(ws, line)
        decision = json.loads(asked.stdout)["hookSpecificOutput"]
        assert asked.returncode == 0 and decision["permissionDecision"] == "ask" and RANK_URL in decision["permissionDecisionReason"] and needle in decision["permissionDecisionReason"], line
        assert run_hook(ws, line + " --clear").returncode == 2, line
        assert run_hook(ws, line, agent_type="pf-agt-code-explorer").returncode == 2, line


# --- GitHub read forms (IMP-062/065 Amendment 2) and guard-path publishing ---
R = "--repo mrturo-pf/pf-base"


@pytest.mark.parametrize("line", [
    f"gh issue view 83 {R} --json number,state,labels,projectItems",
    f"gh issue list {R} --json number,state --state open --limit 50 --label improvement",
    "gh project item-list 1 --owner mrturo-pf --format json --limit 100",
    "gh api repos/mrturo-pf/pf-svc-reference/branches/main/protection",
    "gh api repos/mrturo-pf/pf-db/branches/main/protection/required_status_checks",
    f"unset HTTPS_PROXY && gh issue view 7 {R} --json state",
])
def test_github_read_forms_are_allowed(ws, line):
    assert git_guard.evaluate(line, str(ws), credential_problem) == ("allow", None), line


@pytest.mark.parametrize("line", [
    "gh issue view 83 --repo mrturo-pf/pf-db --json state",
    f"gh issue view 83 {R}",
    f"gh issue view 83 {R} --json state --web",
    f"gh issue view 83 {R} --json comments",
    f"gh issue view 83 {R} --json title",
    f"gh issue view 83 {R} --json body",
    f"gh issue list {R} --json number,title",
    f"gh issue list {R} --json number,body",
    f"gh issue view https://github.com/x/y/issues/1 {R} --json state",
    f"gh issue list {R} --json state --limit 500",
    f"gh issue list {R} --json state --state weird",
    "gh project item-list 2 --owner mrturo-pf --format json",
    "gh project item-list 1 --owner other --format json",
    "gh project item-list 1 --owner mrturo-pf --format json --jq .x",
    "gh api repos/mrturo-pf/pf-db/branches/main/protection -X DELETE",
    "gh api repos/mrturo-pf/pf-db/branches/main/protection --method PUT",
    "gh api repos/other/pf-db/branches/main/protection",
    "gh api repos/mrturo-pf/pf-db/issues",
    "gh api graphql",
    f"gh issue view 83 {R} --json state > out",
    f"gh issue view 83 {R} --json state | cat",
])
def test_github_read_forms_refuse_everything_else(ws, line):
    assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line


def stage(ws, name, text="x"):
    path = ws / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)
    git(ws, "add", "--", name)


COMMIT = lambda ws: f"git -C {ws} commit -m 'chore: x'"  # noqa: E731


@pytest.mark.parametrize("name", [".claude/hooks/x.py", ".agents/roles/pf-agt-git.md", "scripts/sync-agents.py"])
def test_guard_paths_commit_asks_in_default_mode_only(ws, name):
    stage(ws, name)
    verdict, reason = git_guard.evaluate(COMMIT(ws), str(ws), credential_problem, "default")
    assert verdict == "ask" and name.split("/")[-1] in reason
    for mode in ("auto", "plan", "bypassPermissions", "", None):
        assert git_guard.evaluate(COMMIT(ws), str(ws), credential_problem, mode)[0] == "deny", mode


def test_guard_paths_add_asks_in_default_mode(ws):
    (ws / ".claude").mkdir(exist_ok=True)
    (ws / ".claude/a.md").write_text("x")
    line = f"git -C {ws} add -- .claude/a.md"
    assert git_guard.evaluate(line, str(ws), credential_problem, "default")[0] == "ask"
    assert git_guard.evaluate(line, str(ws), credential_problem, "auto")[0] == "deny"


@pytest.mark.parametrize("name", [".githooks/pre-commit", "Makefile", "x.mk", ".pre-commit-config.yaml", ".gitmodules", ".gitattributes", "scripts/quality/x.py", ".github/workflows/x.yml"])
def test_hook_and_build_paths_stay_owner_only_even_in_default_mode(ws, name):
    line = f"git -C {ws} add -- {name}"
    (ws / name).parent.mkdir(parents=True, exist_ok=True)
    (ws / name).write_text("x")
    assert git_guard.evaluate(line, str(ws), credential_problem, "default")[0] == "deny"


@pytest.mark.parametrize("mode", ["default", "auto", "plan", "bypassPermissions", "", None])
def test_github_workflows_are_denied_in_every_mode(ws, mode):
    name = ".github/workflows/x.yml"
    (ws / ".github/workflows").mkdir(parents=True)
    (ws / name).write_text("x")
    assert git_guard.evaluate(f"git -C {ws} add -- {name}", str(ws), credential_problem, mode)[0] == "deny"
    git(ws, "add", "-f", name)
    assert git_guard.evaluate(COMMIT(ws), str(ws), credential_problem, mode)[0] == "deny"
    git(ws, "commit", "-q", "-m", "ci")
    assert git_guard.evaluate(f"git -C {ws} {PUSH}", str(ws), credential_problem, mode)[0] == "deny"


def test_ordinary_paths_still_allow_without_a_mode(ws):
    stage(ws, "docs/a.md")
    assert git_guard.evaluate(COMMIT(ws), str(ws), credential_problem) == ("allow", None)


# --- review follow-ups: `--flag=value`, prompt marker, push of guard paths, wiring, relative paths and symlinks ---
@pytest.mark.parametrize("line", [
    f"gh issue view 83 {R} --json=number",
    f"gh issue view 83 {R} --json number --json state",
    f"gh issue view 83 {R} --json",
    f"gh issue list {R} --json number --label",
    f"gh issue list {R} --json number --label=improvement",
    f"gh issue list {R} --json number --label unknown",
    f"gh issue list {R} --json number --label improvement,unknown",
    "gh project item-list 1 --owner=mrturo-pf --format json",
    "gh project item-list 1 --owner mrturo-pf --format json --limit",
])
def test_gh_read_flags_take_one_spelling_each_and_known_labels(ws, line):
    assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line


def test_the_requested_negative_probe(ws):
    for line in (f"gh issue view 83 {R} --json title", f"gh issue view 83 {R} --json=number"):
        assert git_guard.evaluate(line, str(ws), credential_problem)[0] == "deny", line
    assert git_guard.evaluate(f"gh issue view 83 {R} --json number,state", str(ws), credential_problem) == ("allow", None)


def test_guard_prompt_marks_a_truncated_list(ws):
    names = [f".claude/f{n:02d}.md" for n in range(git_guard.LISTED_FILES + 1)]
    for name in names:
        stage(ws, name)
    verdict, reason = git_guard.evaluate(COMMIT(ws), str(ws), credential_problem, "default")
    assert verdict == "ask" and ".claude/f24.md [blob " in reason and " ..." in reason and "f25.md" not in reason
    git(ws, "reset", "-q", names[-1])
    reason = git_guard.evaluate(COMMIT(ws), str(ws), credential_problem, "default")[1]
    assert "f24.md [blob " in reason and " ..." not in reason


def commit_on_branch(ws, name):
    stage(ws, name)
    git(ws, "commit", "-q", "-m", "guard")


@pytest.mark.parametrize("name", [".claude/hooks/x.py", ".agents/roles/x.md"])
def test_push_of_guard_paths_asks_in_default_mode_only(ws, name):
    commit_on_branch(ws, name)
    verdict, reason = git_guard.evaluate(f"git -C {ws} {PUSH}", str(ws), credential_problem, "default")
    assert verdict == "ask" and "INCLUDING GUARD PATHS" in reason and f"{name} [blob " in reason
    for mode in ("auto", "plan", "bypassPermissions", "", None):
        assert git_guard.evaluate(f"git -C {ws} {PUSH}", str(ws), credential_problem, mode)[0] == "deny", mode


def test_push_without_guard_paths_does_not_say_guard(ws):
    reason = git_guard.evaluate(f"git -C {ws} {PUSH}", str(ws), credential_problem, "default")[1]
    assert "GUARD" not in reason


def test_permission_mode_reaches_git_guard_through_the_hook(ws):
    (ws / ".claude").mkdir()
    (ws / ".claude/x").write_text("x")
    line = f"git -C {ws} add -- .claude/x"
    asked = run_hook(ws, line, permission_mode="default")
    assert asked.returncode == 0 and json.loads(asked.stdout)["hookSpecificOutput"]["permissionDecision"] == "ask"
    for mode in ("auto", None):
        denied = run_hook(ws, line, permission_mode=mode)
        assert denied.returncode == 2 and "normal (default) permission mode" in denied.stderr, mode


def test_relative_and_dotted_paths_to_guard_paths_are_still_guarded(ws):
    (ws / ".claude").mkdir()
    (ws / ".claude/x").write_text("x")
    for name in ("./.claude/x", ".claude//x", "docs/../.claude/x"):
        line = f"git -C {ws} add -- '{name}'"
        assert git_guard.evaluate(line, str(ws), credential_problem, "default")[0] in ("ask", "deny"), name
    assert git_guard.evaluate(f"git -C {ws} add -- './.claude/x'", str(ws), credential_problem, "default")[0] == "ask"
    assert git_guard.evaluate(f"git -C {ws} add -- './.claude/x'", str(ws), credential_problem, "auto")[0] == "deny"
    assert git_guard.evaluate(f"git -C {ws} add -- 'docs/../.claude/x'", str(ws), credential_problem, "default")[0] == "deny"  # `..` never allowed


@pytest.mark.parametrize("target", [".github", ".claude"])
def test_symlinks_to_protected_or_guard_paths(ws, target):
    (ws / target / "sub").mkdir(parents=True)
    (ws / target / "sub/f").write_text("x")
    (ws / "lnk").symlink_to(ws / target)
    # through the link the file is the protected one: never allowed in any mode (.github) or only asked in default (.claude)
    expected = "deny" if target == ".github" else "ask"
    assert git_guard.evaluate(f"git -C {ws} add -- lnk/sub/f", str(ws), credential_problem, "default")[0] == expected
    assert git_guard.evaluate(f"git -C {ws} add -- lnk/sub/f", str(ws), credential_problem, "auto")[0] == "deny"


def test_a_staged_symlink_to_github_denies_the_commit(ws):
    (ws / ".github").mkdir()
    (ws / ".github/f").write_text("x")
    (ws / "lnk").symlink_to(ws / ".github/f")
    git(ws, "add", "--", "lnk")
    for mode in ("default", "auto", None):
        assert git_guard.evaluate(COMMIT(ws), str(ws), credential_problem, mode)[0] == "deny", mode
    assert git_guard.evaluate(f"git -C {ws} add -- lnk", str(ws), credential_problem, "default")[0] == "deny"


def test_guard_prompts_carry_a_content_fingerprint(ws):
    stage(ws, ".claude/hooks/fp.py")
    reason = git_guard.evaluate(COMMIT(ws), str(ws), credential_problem, "default")[1]
    blob = git(ws, "rev-parse", ":.claude/hooks/fp.py").strip()[:10]
    assert f".claude/hooks/fp.py [blob {blob} +1/-0]" in reason


def test_fingerprint_uses_the_real_name_not_the_printable_one(ws):
    stage(ws, ".claude/hooks/a\u200bb.py")
    stage(ws, ".claude/hooks/aXb.py", "y\ny\n")
    git(ws, "reset", "-q", ".claude/hooks/aXb.py")
    reason = git_guard.evaluate(COMMIT(ws), str(ws), credential_problem, "default")[1]
    assert "a?b.py [blob " in reason and "+2/-0" not in reason
