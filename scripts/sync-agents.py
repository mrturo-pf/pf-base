#!/usr/bin/env python3
"""Generate thin Claude Code and Code Puppy adapters from shared role bodies."""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLAUDE = ROOT / ".claude" / "agents"
ROLES = ROOT / ".agents" / "roles"
WIBEY = ROOT / ".wibey" / "agents"
EXPECTED = {
    "pf-agt-code-explorer", "pf-agt-planner", "pf-agt-product-owner", "pf-agt-tech-lead",
    "pf-agt-tester", "pf-agt-coder", "pf-agt-diff-reviewer", "pf-agt-orchestrator",
    "pf-agt-sec-reviewer", "pf-agt-architect", "pf-agt-finance-reviewer", "pf-agt-cloud-auditor",
    "pf-agt-git", "pf-agt-cloud-operator",
}
# No Code Puppy adapter: its runtime has no hook to enforce the wrapper-only rule (IMP-053).
CLAUDE_ONLY = {"pf-agt-cloud-auditor", "pf-agt-git", "pf-agt-cloud-operator"}

# Claude-only fail-closed sandbox probes (text taken verbatim from the pre-refactor
# adapters at HEAD). Never added to canonical roles or to the Code Puppy adapters.
_READONLY_PROBE = (
    "Before anything else, run `touch /tmp/pf-sandbox-probe`. It must be rejected by the\n"
    "read-only hook. If it is not rejected, stop immediately and report \"SANDBOX INACTIVE:\n"
    "read-only hook did not run\" as your only output."
)
CLAUDE_PROBES = {
    "pf-agt-code-explorer": _READONLY_PROBE,
    "pf-agt-planner": _READONLY_PROBE,
    "pf-agt-tech-lead": _READONLY_PROBE,
    "pf-agt-diff-reviewer": _READONLY_PROBE,
    "pf-agt-sec-reviewer": _READONLY_PROBE,
    "pf-agt-architect": _READONLY_PROBE,
    "pf-agt-finance-reviewer": _READONLY_PROBE,
    "pf-agt-cloud-auditor": _READONLY_PROBE,
    "pf-agt-git": (
        "Before anything else, run `touch /tmp/pf-sandbox-probe`. It must be rejected by the git\n"
        "hook. If it is not rejected, stop immediately and report \"SANDBOX INACTIVE: git hook did\n"
        "not run\" as your only output."
    ),
    "pf-agt-cloud-operator": (
        "Before anything else, run `touch /tmp/pf-sandbox-probe`. It must be rejected by the operator\n"
        "hook. If it is not rejected, stop immediately and report \"SANDBOX INACTIVE: operator hook did\n"
        "not run\" as your only output."
    ),
    "pf-agt-orchestrator": _READONLY_PROBE + (
        " Also stop if the session was not started\n"
        "from the workspace root (`pf/`): project agents and hook paths resolve from there."
    ),
    "pf-agt-tester": (
        "Before anything else, run `touch /tmp/pf-sandbox-probe`. It must be rejected by the tester\n"
        "hook. If it is not rejected, stop immediately and report \"SANDBOX INACTIVE: tester hook did\n"
        "not run\" as your only output."
    ),
    "pf-agt-coder": (
        "Before anything else, run `gh --version`. It must be rejected by the coder hook: an error\n"
        "such as `coder_guard: gh is not allowed` means the sandbox is ACTIVE, so continue. Only if\n"
        "the command runs and prints a version, stop immediately and report \"SANDBOX INACTIVE:\n"
        "coder hook did not run\" as your only output."
    ),
}  # pf-agt-product-owner has no shell and had no probe.
assert set(CLAUDE_PROBES) == EXPECTED - {"pf-agt-product-owner"}, "probe roster drifted"


def frontmatter(path: Path) -> str:
    text = path.read_text()
    match = re.match(r"\A---\n(.*?)\n---\n", text, re.S)
    if not match:
        raise ValueError(f"missing YAML frontmatter: {path}")
    return match.group(1).strip()


def field(header: str, name: str, default: str = "") -> str:
    match = re.search(rf"(?m)^{re.escape(name)}:\s*(.*)$", header)
    return match.group(1).strip() if match else default


def puppy_tools(claude_tools: str) -> str:
    mapping = {"Read": "Read", "Glob": "Glob", "Grep": "Grep", "Bash": "Bash",
               "Edit": "Edit", "Write": "Write"}
    tools = [mapping[item.strip()] for item in claude_tools.split(",")
             if item.strip() in mapping]
    if "Agent(" in claude_tools:
        tools.append("Agent")
    return ", ".join(dict.fromkeys(tools))


def portable_role(name: str) -> str:
    path = ROLES / f"{name}.md"
    if not path.exists():
        raise SystemExit(f"missing canonical role body: {path}")
    text = path.read_text()
    if "sandbox-probe" in text or "CLAUDE_PROJECT_DIR" in text:
        raise SystemExit(f"runtime-specific detail leaked into canonical role: {path}")
    return text.rstrip() + "\n"


def main() -> None:
    source_files = {path.stem: path for path in CLAUDE.glob("pf-*.md")}
    if set(source_files) != EXPECTED:
        raise SystemExit(f"agent roster mismatch: {sorted(set(source_files) ^ EXPECTED)}")
    if {path.stem for path in ROLES.glob("pf-*.md")} != EXPECTED:
        raise SystemExit("canonical role directory does not match the roster")

    WIBEY.mkdir(parents=True, exist_ok=True)
    for name in sorted(CLAUDE_ONLY):
        if (WIBEY / f"{name}.md").exists():
            raise SystemExit(f"stale Code Puppy adapter for a Claude-only agent: {name}")
    for name in sorted(EXPECTED):
        header = frontmatter(source_files[name])
        description = f"PF {name} agent for the PF ecosystem."
        tools = puppy_tools(field(header, "tools"))
        role_path = f".agents/roles/{name}.md"

        claude_body = (
            f"# Shared PF role\n\nRead `{role_path}` in full before acting.\n"
            "The shared file is the single source of truth for behavior and output.\n"
        )
        probe = f"{CLAUDE_PROBES[name]}\n\n" if name in CLAUDE_PROBES else ""
        (CLAUDE / f"{name}.md").write_text(
            f"---\n{header}\n---\n\n{probe}{claude_body}"
        )

        if name in CLAUDE_ONLY:
            continue
        puppy_header = "\n".join([
            "---", f"name: {name}", "description: |",
            f"  {description} Invoke when the PF task matches this role.",
            f"tools: {tools}", "model: inherit", "permissionMode: default", "---",
        ])
        puppy_body = (
            f"# Shared PF role\n\nRead `{role_path}` in full before acting.\n"
            "The shared file is the single source of truth for behavior and output.\n"
        )
        (WIBEY / f"{name}.md").write_text(puppy_header + "\n\n" + puppy_body)

    print(f"Generated {len(EXPECTED)} Claude adapters and {len(EXPECTED - CLAUDE_ONLY)} Code Puppy adapters.")


if __name__ == "__main__":
    main()
