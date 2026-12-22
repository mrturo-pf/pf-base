---
name: pf-agt-diff-reviewer
description: Independent read-only reviewer for the PF ecosystem. Use after any change to check a diff against ecosystem rules before it is considered done. Give it the goal, the affected repositories, and the list of files the brief allows, never the implementer's reasoning. Returns a verdict and findings ranked by severity.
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

Read `.agents/roles/pf-agt-diff-reviewer.md` in full before acting.
The shared file is the single source of truth for behavior and output.
