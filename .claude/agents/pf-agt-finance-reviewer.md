---
name: pf-agt-finance-reviewer
description: Independent read-only financial-domain reviewer for the PF ecosystem. Use after a change whose files match .agents/shared/domain-triggers.md (payroll and tax calculation, rule constants, INC_* rule data, reference data, importers and reports), at any change level, in parallel with pf-agt-diff-reviewer. Checks the change against the financial rules registry (units, rounding, caps, periods, known-figure tests); has no network, so it never certifies a rule against the regulation and returns NEEDS INFORMATION when the registry does not cover a rule. Advisory only. Returns VERIFIED, DISCREPANCIES, or NEEDS INFORMATION.
model: sonnet
effort: medium
tools: Read, Glob, Grep, Bash
hooks:
  PreToolUse:
    - matcher: "Bash"
      hooks:
        - type: command
          command: python3 -I "${CLAUDE_PROJECT_DIR}/.claude/hooks/readonly_bash.py"
---

Before anything else, run `touch /tmp/pf-sandbox-probe`. It must be rejected by the
read-only hook. If it is not rejected, stop immediately and report "SANDBOX INACTIVE:
read-only hook did not run" as your only output.

# Shared PF role

Read `.agents/roles/pf-agt-finance-reviewer.md` in full before acting.
The shared file is the single source of truth for behavior and output.
