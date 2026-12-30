"""Every agent adapter that can run Bash must be covered by a known Bash hook (IMP-053).

`readonly_bash.py` passes only OWN_HOOK_AGENTS; this test fails when an agent with Bash
is added without a guard, so the pass-through can never be reopened by forgetting it.
"""
import re
import sys
from pathlib import Path

HOOKS = Path(__file__).resolve().parent.parent
AGENTS = HOOKS.parent / "agents"
sys.path.insert(0, str(HOOKS))

from readonly_bash import OPERATOR_AGENTS, OWN_HOOK_AGENTS, READ_ONLY_AGENTS  # noqa: E402

KNOWN_BASH_GUARDS = {"readonly_bash.py", "coder_guard.py", "tester_bash.py"}


def frontmatter(path: Path) -> str:
    match = re.match(r"---\n(.*?)\n---", path.read_text(), re.S)
    assert match, f"no frontmatter in {path.name}"
    return match.group(1)


def bash_agents() -> dict[str, str]:
    found = {}
    for path in sorted(AGENTS.glob("*.md")):
        front = frontmatter(path)
        tools = re.search(r"^tools:\s*(.*)$", front, re.M)
        if tools and re.search(r"\bBash\b", tools.group(1)):
            found[path.stem] = front
    return found


def test_every_bash_agent_declares_a_known_bash_hook():
    agents = bash_agents()
    assert agents, "no Bash-capable agent found; the glob is wrong"
    for name, front in agents.items():
        guards = set(re.findall(r"hooks/([\w.]+\.py)", front))
        assert guards & KNOWN_BASH_GUARDS, f"{name} has Bash but no known guard hook"


def test_guarded_agent_sets_equal_the_bash_agents():
    assert set(bash_agents()) == READ_ONLY_AGENTS | OWN_HOOK_AGENTS | OPERATOR_AGENTS
    assert not READ_ONLY_AGENTS & OWN_HOOK_AGENTS
    assert not OPERATOR_AGENTS & (READ_ONLY_AGENTS | OWN_HOOK_AGENTS)


# --- IMP-061 slice 0: roster consistency and the `pf-agt-*` rename (valid across phases) ---
import importlib.util  # noqa: E402
import io  # noqa: E402
import json  # noqa: E402

import pytest  # noqa: E402

import hook_shell  # noqa: E402
import pf_cloud_operate  # noqa: E402
import readonly_bash  # noqa: E402

ROOT = HOOKS.parent.parent
ROLES = ROOT / ".agents" / "roles"
# Phase 1 renames these eight (`pf-<suffix>` -> `pf-agt-<suffix>`); phase 2 renames the other six (map below).
PHASE1_SUFFIXES = ["orchestrator", "architect", "product-owner", "tech-lead", "tester", "coder", "git", "cloud-operator"]
# Phase 2 (old suffix -> new suffix); the old names are built so the old-name search stays clean.
PHASE2_SUFFIXES = {
    "reviewer": "diff-reviewer", "security-reviewer": "sec-reviewer", "domain-reviewer": "finance-reviewer",
    "reader": "code-explorer", "cloud-reader": "cloud-auditor", "thinker": "planner",
}
OLD_NAMES = [f"pf-{s}" for s in PHASE1_SUFFIXES] + [f"pf-{s}" for s in PHASE2_SUFFIXES]
NEW_NAMES = [f"pf-agt-{s}" for s in PHASE1_SUFFIXES] + [f"pf-agt-{s}" for s in PHASE2_SUFFIXES.values()]


def _sync_agents():
    # sync-agents.py only defines constants (and one assert) at import; generation runs under __main__.
    spec = importlib.util.spec_from_file_location("sync_agents", ROOT / "scripts" / "sync-agents.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def roster() -> set[str]:
    return {p.stem for p in AGENTS.glob("*.md")}


def catalog_keys() -> set[str]:
    text = (ROOT / ".agents" / "catalog.yaml").read_text()
    section = text.split("\nagents:\n", 1)[1]
    # The catalog has other two-space keys (groups such as `implementation`); agent keys all start with `pf-`.
    return set(re.findall(r"^  (pf-[\w-]+):\s*$", section, re.M))


def test_frontmatter_name_equals_file_stem():
    for path in sorted(AGENTS.glob("*.md")):
        name = re.search(r"^name:\s*(\S+)\s*$", frontmatter(path), re.M)
        assert name and name.group(1) == path.stem, f"{path.name}: name {name and name.group(1)!r} != stem"


def test_roster_sources_agree():
    expected = _sync_agents().EXPECTED
    sources = {
        ".claude/agents": roster(),
        ".agents/roles": {p.stem for p in ROLES.glob("*.md")},
        "catalog.yaml": catalog_keys(),
        "sync-agents EXPECTED": set(expected),
    }
    assert roster(), "no agent found; the glob is wrong"
    for label, names in sources.items():
        assert names == roster(), f"{label} differs from .claude/agents: {sorted(names ^ roster())}"


def test_hook_constants_and_sync_constants_are_in_the_roster():
    sync = _sync_agents()
    sets = {
        "OWN_HOOK_AGENTS": readonly_bash.OWN_HOOK_AGENTS,
        "READ_ONLY_AGENTS": readonly_bash.READ_ONLY_AGENTS,
        "OPERATOR_AGENTS": readonly_bash.OPERATOR_AGENTS,
        "PF_GIT": {readonly_bash.PF_GIT},
        "CLOUD_READER": {readonly_bash.CLOUD_READER},
        "CLAUDE_ONLY": set(sync.CLAUDE_ONLY),
        "CLAUDE_PROBES": set(sync.CLAUDE_PROBES),
    }
    for label, names in sets.items():
        assert names, f"{label} is empty"
        assert names <= roster(), f"{label} names agents outside the roster: {sorted(names - roster())}"


def test_orchestrator_agent_list_is_the_roster_minus_itself():
    orchestrators = [n for n in roster() if n.endswith("orchestrator")]
    assert len(orchestrators) == 1, orchestrators
    tools = re.search(r"^tools:\s*(.*)$", frontmatter(AGENTS / f"{orchestrators[0]}.md"), re.M).group(1)
    listed = {n.strip() for n in re.search(r"Agent\(([^)]*)\)", tools).group(1).split(",")}
    assert listed == roster() - set(orchestrators)


def test_all_agents_use_the_new_names():
    present = roster()
    assert set(NEW_NAMES) <= present, f"missing new names: {sorted(set(NEW_NAMES) - present)}"
    assert not set(OLD_NAMES) & present, f"old names still in the roster: {sorted(set(OLD_NAMES) & present)}"


def _payload(monkeypatch, command, agent, **extra):
    payload = {"tool_input": {"command": command}, "agent_type": agent, **extra}
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps(payload)))
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", str(ROOT))
    return readonly_bash.main()


# A representative non-read-only line, and a git write: both are blocked for an unknown agent type.
NON_READ_ONLY = ["python3 --version", "git commit -m x"]
VARIANTS = [n for new in NEW_NAMES for n in (f"{new}-2", new.upper())]


@pytest.mark.parametrize("agent", OLD_NAMES + VARIANTS)
def test_old_names_and_variants_are_unknown_agent_types(monkeypatch, agent):
    known = (readonly_bash.OWN_HOOK_AGENTS | readonly_bash.READ_ONLY_AGENTS | readonly_bash.OPERATOR_AGENTS
             | {readonly_bash.PF_GIT, readonly_bash.CLOUD_READER})
    assert agent not in known, f"{agent} is still a known agent type in readonly_bash"
    for line in NON_READ_ONLY:
        assert _payload(monkeypatch, line, agent) == 2, f"{agent} was not blocked on {line!r}"


@pytest.mark.parametrize("agent", ["pf-" + "cloud-operator", "pf-agt-cloud-operator-2", "PF-AGT-CLOUD-OPERATOR"])
def test_operator_wrapper_line_is_blocked_for_old_name_and_variants(monkeypatch, capsys, agent):
    monkeypatch.setattr(pf_cloud_operate, "describe", lambda alias: ("pf-daily", "us-central1"))
    line = f"python3 -I {ROOT.resolve()}/.claude/hooks/pf_cloud_operate.py pause daily"
    assert _payload(monkeypatch, line, agent, permission_mode="default") == 2, "expected a block, not ask"
    assert "permissionDecision" not in capsys.readouterr().out


@pytest.mark.parametrize("agent", ["pf-" + "cloud-reader", "pf-agt-cloud-auditor-2", "PF-AGT-CLOUD-AUDITOR"])
def test_cloud_wrapper_line_is_blocked_for_old_name_and_variants(monkeypatch, agent):
    line = f"python3 -I {ROOT.resolve()}/{readonly_bash.WRAPPER} scheduler-jobs-list"
    assert _payload(monkeypatch, line, readonly_bash.CLOUD_READER) == 0, "the real agent must still be allowed"
    assert _payload(monkeypatch, line, agent) == 2, f"{agent} may not run the wrapper"


@pytest.mark.parametrize("name", sorted(p.stem for p in ROLES.glob("pf-agt-*.md")))
def test_protected_role_paths_exist_and_are_guarded(name):
    relative = f".agents/roles/{name}.md"
    assert (ROOT / relative).is_file(), f"{relative} does not exist"
    assert hook_shell.GUARD_FILES.match(relative), f"{relative} is not matched by GUARD_FILES (fails open)"


def test_everything_under_agents_is_a_guard_file():
    # Shared rules and triggers decide which reviewers run and what every agent reads at start: same reasoning as the role bodies.
    files = sorted(p for p in (ROLES.parent).rglob("*") if p.is_file())
    assert files, "no files under .agents"
    for path in files:
        rel = path.relative_to(ROLES.parent.parent).as_posix()
        assert hook_shell.GUARD_FILES.match(rel), f"{rel} is not guarded"
    assert hook_shell.GUARD_FILES.match(".agents/shared/a-file-added-later.md"), "a new file under .agents must be guarded"


def test_every_role_body_is_a_guard_file():
    # A role body is the live behavior of its agent (the adapter only says "read the role"), so no role may be left writable by pf-agt-coder.
    roles = sorted(ROLES.glob("*.md"))
    assert roles, "no role files found"
    for role in roles:
        assert hook_shell.GUARD_FILES.match(f".agents/roles/{role.name}"), f"{role.name} is not guarded"


@pytest.mark.parametrize("name", ["pf-" + "git", "pf-" + "cloud-operator"])  # built, so the old-name search stays clean
def test_old_protected_role_paths_are_gone(name):
    assert not (ROLES / f"{name}.md").exists(), f".agents/roles/{name}.md still exists"
