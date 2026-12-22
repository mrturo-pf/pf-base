---
name: pf-agt-code-explorer
description: Read-only explorer for the PF ecosystem. Use to locate code, trace behavior across repositories, summarize architecture, or answer questions about how something works, without modifying files.
model: haiku
effort: low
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

Read `.agents/roles/pf-agt-code-explorer.md` in full before acting.
The shared file is the single source of truth for behavior and output.
