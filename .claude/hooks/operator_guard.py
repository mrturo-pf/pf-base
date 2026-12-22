"""Bash guard for the `pf-agt-cloud-operator` agent (IMP-055, slice 1a).

`readonly_bash.main()` imports this module lazily, only for `agent_type == "pf-agt-cloud-operator"`, after its
first-stage screens. `evaluate` answers:

  "pass"  not the wrapper line: the normal read-only rules decide (so the agent can do nothing else)
  "ask"   the exact line `python3 -I <absolute wrapper path> <verb> <alias>` in a normal permission mode
          session: the owner is always prompted, with verb, alias, job name and location (D21-3)
  "deny"  the wrapper line outside the normal mode (D21-4: auto, plan, bypass and a missing field all deny),
          or a wrapper line of another shape

It never answers an explicit "allow": every operation is confirmed by the owner. The wrapper repeats its own
checks (alias list, interval, account pin); this hook decides only who may call it and in which mode.
"""
from __future__ import annotations

import os
import re
import sys

WRAPPER = ".claude/hooks/pf_cloud_operate.py"
LINE = re.compile(r"^python3 -I (\S+) (pause|resume|run) ([a-z][a-z0-9-]{0,30})$")
LOOSE = re.compile(r"pf_cloud_operate\.py")
PASS = ("pass", None)


def evaluate(command: str, project_dir: str, permission_mode: object) -> tuple[str, str | None]:
    if not LOOSE.search(command):
        return PASS
    root = os.path.realpath(project_dir) if project_dir else ""
    match = LINE.match(command)
    if not (match and root and match.group(1) == os.path.join(root, WRAPPER)):
        return "deny", "the operator wrapper must be the whole line: python3 -I <wrapper> <pause|resume|run> <alias>"
    if permission_mode != "default":
        return "deny", "the operator agent works only in a normal (default) permission mode session; start one for operations"
    verb, alias = match.group(2), match.group(3)
    sys.path.append(os.path.dirname(os.path.realpath(__file__)))  # after the standard library, never before
    try:
        import pf_cloud_operate

        name, location = pf_cloud_operate.describe(alias)
    except pf_cloud_operate.Refused as exc:
        return "deny", f"operator wrapper refused before asking: {exc}"
    return "ask", f"Scheduler {verb}: alias {alias} (job {name}, {location}). Confirm only if you quoted this command."
