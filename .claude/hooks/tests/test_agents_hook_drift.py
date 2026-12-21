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
