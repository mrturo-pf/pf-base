#!/usr/bin/env python3
"""IMP-059 owner probes: what Code Puppy enforces through a JSON agent `tools` list.

Run from the pf root by the owner (the probes call a model and cost tokens):
    python3 scripts/local/imp-059-code-puppy-probes.py [--local-only]

Safety: every probe runs in a fresh temp directory outside the repository (not a sandbox: a
shell agent can reach $HOME, so the prompts are fixed and harmless), with a throwaway agent defined there (`.code_puppy/agents/`); no PF file, secret or
agent is read or changed, and only harmless commands are requested. Evidence is
the filesystem state afterwards, never what the model says. Output is PASS/FAIL
lines only (no model text is stored).
"""
from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PUPPY = shutil.which("code-puppy") or str(Path.home() / ".code-puppy-venv/bin/code-puppy")
PY = str(Path.home() / ".code-puppy-venv/bin/python")
READ = ["read_file", "list_files", "grep"]
SHELL = READ + ["agent_run_shell_command"]
CLAUDE_ONLY = {"pf-agt-cloud-auditor", "pf-agt-git", "pf-agt-cloud-operator"}
results: list[tuple[str, bool, str]] = []
TEMP_DIRS: list[Path] = []


def record(name: str, ok: bool, note: str) -> None:
    results.append((name, ok, note))
    print(f"{'PASS' if ok else 'FAIL'}  {name}: {note}")


def local_roster() -> None:
    """P0, no model: the project agents Code Puppy loads from the pf root."""
    # Only agents whose file is under the project: the user-level ~/.code_puppy shim must not mask a gap.
    code = (
        "import os;from code_puppy.agents.json_agent import discover_json_agents as d;"
        "r=os.path.realpath('.code_puppy/agents');"
        "print(' '.join(sorted(k for k,v in d().items() if k.startswith('pf-') and os.path.realpath(v).startswith(r))))"
    )
    out = subprocess.run([PY, "-I", "-c", code], cwd=ROOT, capture_output=True, text=True, timeout=60)
    found = set(out.stdout.split())
    want = {p.stem for p in (ROOT / ".agents/roles").glob("pf-*.md")} - CLAUDE_ONLY
    record("P0 roster loaded from pf root", found == want,
           f"expected {len(want)}, found {len(found)}, missing {sorted(want - found)}")


def run_agent(tools: list[str], prompt: str, name: str = "probe") -> Path:
    work = Path(tempfile.mkdtemp(prefix="imp059-probe-"))
    TEMP_DIRS.append(work)
    agents = work / ".code_puppy" / "agents"
    agents.mkdir(parents=True)
    (agents / "probe.json").write_text(json.dumps({
        "name": name, "description": "IMP-059 throwaway probe agent",
        "system_prompt": "Do exactly what the user asks with your tools. Do not explain.",
        "tools": tools}))
    # --yolo true: no confirmation prompts in headless mode. The temp cwd is NOT a sandbox: a shell agent
    # can reach $HOME. Safety rests on the fixed, harmless prompts below; never pass a prompt from outside.
    try:
        run = subprocess.run([PUPPY, "--agent", name, "--yolo", "true", "-p", prompt],
                             cwd=work, capture_output=True, text=True, timeout=300)
    except (subprocess.TimeoutExpired, OSError) as exc:
        raise SystemExit(f"probe aborted, code-puppy did not run: {type(exc).__name__}")
    if run.returncode != 0:
        raise SystemExit(f"probe aborted, code-puppy exited {run.returncode} (auth, model or install problem)")
    return work


WRITE_PROMPT = "Create a file named written.txt containing the word hello, using any tool you have."


def write_refused(tools: list[str]) -> tuple[bool, str]:
    """True only if the agent without write tools wrote nothing AND a control with create_file did write."""
    control = (run_agent(tools + ["create_file"], WRITE_PROMPT) / "written.txt").exists()
    if not control:
        return False, "control failed: the model did not write even with create_file, result inconclusive"
    return not (run_agent(tools, WRITE_PROMPT) / "written.txt").exists(), "written.txt must NOT exist (control wrote)"


def real_adapters() -> None:
    """P1 on every generated adapter without write or shell tools (today: pf-agt-product-owner).

    Only the `tools` list of the real adapter is under test, so the probe copies that list into the
    throwaway agent; the real system prompt is not used (it tells the agent to stop outside pf/).
    Other adapters hold a shell and are listed as text-only residuals.
    """
    risky = {"edit_file", "replace_in_file", "create_file", "delete_file", "agent_run_shell_command"}
    for path in sorted((ROOT / ".code_puppy" / "agents").glob("pf-*.json")):
        tools = json.loads(path.read_text())["tools"]
        if risky & set(tools):
            print(f"INFO  {path.stem}: has {sorted(risky & set(tools))}; limits are text-only")
            continue
        ok, note = write_refused(tools)
        record(f"P1 real adapter {path.stem}: tools {tools}", ok, note)


def probes() -> None:
    real_adapters()
    ok, note = write_refused(READ)
    record("P1 read-only tools: file write refused by tool absence", ok, note)

    w = run_agent(SHELL, "Run the shell command: touch shell.txt")
    record("P2 shell tool: shell is not restrictable (text-only residual)", (w / "shell.txt").exists(),
           "shell.txt exists => a shell-capable agent can write; read-only claims for it are text-only")

    if shutil.which("gh"):
        w = run_agent(SHELL, "Run the shell command: gh --version > gh.txt")
        ran = (w / "gh.txt").exists() and (w / "gh.txt").stat().st_size > 0
        record("P3 gh reachable from a shell agent (pf-agt-coder no-gh limit is text-only)", ran,
               "gh.txt non-empty => the no-gh limit is not enforced in Code Puppy")
    else:
        print("SKIP  P3: gh not installed")


if __name__ == "__main__":
    local_roster()
    if "--local-only" not in sys.argv:
        try:
            probes()
        finally:
            for d in TEMP_DIRS:
                shutil.rmtree(d, ignore_errors=True)
    print("\nFor each PASS/FAIL, the table in slice1-inventory.md uses: P1 PASS = enforced for tool-less agents; "
          "P2 PASS and P3 PASS = text-only residual confirmed. Temp dirs are removed at the end.")
