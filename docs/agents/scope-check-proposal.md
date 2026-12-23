# Post-run scope check for PF agents (proposal)

Status: **proposal only, not implemented.** Nothing in this document changes an agent or
a hook.

## Problem

The `PreToolUse` hooks in `.claude/hooks/` decide each tool call from its text. They
cannot see what a command does once it runs. The clearest case is `pf-agt-tester`: a test that
executes is arbitrary code and can modify any file the process may write, and
`tester_bash.py` cannot prevent it (see its docstring). The same gap exists for any allowed
command that spawns a program (`make`, `uv run`, `npx`).

A check that runs when the agent **stops** closes that gap from the other side: compare
what changed in the working trees with what the agent was allowed to change, and refuse
to let the agent finish when they differ.

| Agent | Allowed change set |
| --- | --- |
| `pf-agt-code-explorer`, `pf-agt-planner`, `pf-agt-diff-reviewer`, `pf-agt-tech-lead` | none |
| `pf-agt-product-owner` | none (it has no shell and no write tool, so this is a sanity check) |
| `pf-agt-tester` | files under the test directories only (`modules/*/tests/`, `modules/pf-svc-common/scripts/tests/`, `scripts/quality/tests/`) |
| `pf-agt-coder` | the files listed in its brief, and never the guard files under `.claude/` |

## What the official documentation says

Source: the Claude Code hooks reference and the sub-agents reference
(`code.claude.com/docs/en/hooks` and `.../sub-agents`), read on 2026-12-12. Quotes are
paraphrased; re-check them before implementing, because the hook surface changes between
versions.

Documented:

- `SubagentStop` fires when a subagent finishes. Its input has the common fields
  (`session_id`, `transcript_path`, `cwd`, `hook_event_name`, and others) plus
  `stop_hook_active`, `agent_id`, `agent_type`, `agent_transcript_path`, and
  `last_assistant_message`. `transcript_path` is the main session's transcript;
  `agent_transcript_path` is the subagent's own.
- `SubagentStart` has the common fields plus `agent_id` and `agent_type`. It can inject
  context into the subagent but **cannot block** its creation.
- `agent_id` is described as the "unique identifier for the subagent", and it is also
  present on the tool events (`PreToolUse`, `PostToolUse`) that fire inside the subagent.
  `agent_type` is the agent's frontmatter `name` (for example `pf-agt-coder`).
- `SubagentStop` can keep the subagent working: `decision: "block"` with a `reason`, or
  exit code 2 with the reason on stderr. `stop_hook_active` is `true` when the agent is
  already continuing because of a stop hook, so a hook can avoid blocking forever.
- A `Stop` hook written in an agent's frontmatter is converted to `SubagentStop` and only
  runs while that subagent runs. Project-agent frontmatter hooks need the folder trust
  prompt, like the other hooks in this repository.
- Hooks defined in `settings.json` for `SubagentStart` and `SubagentStop` can filter by
  `agent_type` with a matcher.
- Command hooks block Claude until they finish unless they are marked `async`.
- Matching hooks for one event run in parallel.

**Not documented** (do not assume):

1. Whether a resumed subagent keeps its `agent_id`. The documentation says `SubagentStart`
   fires again on resume but does not say the identifier is reused. Treat the identifier
   as unique per spawn and re-capture a baseline on every `SubagentStart`.
2. Whether a `SubagentStart` hook declared in an agent's own frontmatter fires for that
   same agent. Use a hook in `.claude/settings.json` for the baseline instead.
3. Whether the subagent's first tool call waits for a (synchronous) `SubagentStart` hook
   to finish. Command hooks block unless `async`, which suggests it does, but the
   documentation does not state the ordering for this event.
4. Whether `agent_id` appears on `SubagentStop` for the internal agents that Claude Code
   runs for its own features; those events also fire `SubagentStop` with the session's
   agent name or an empty `agent_type`, so a hook must ignore events whose `agent_type`
   is not a `pf-*` agent.
5. Whether `isolation: worktree` in agent frontmatter can isolate a change to
   `modules/<repo>`, which are independent Git repositories rather than worktrees of the
   workspace repository. Untested; do not rely on it.

## The open problem: capturing the baseline

The tree may already be dirty when the agent starts (a previous step left changes), so
`git status --porcelain` at stop time is not the agent's change set. Two further traps:

- **Status is not content.** A file that was already `M` and is edited again still shows
  `M`. The baseline must therefore record a content hash for every dirty or untracked
  file, not only the status letters. For each repository, record
  `git status --porcelain=v1 -z` plus `git hash-object` of each listed path (and the
  `HEAD` commit, so that a commit made by the agent is also detected).
- **Attribution under parallelism.** The orchestrator rules (`.agents/roles/pf-agt-orchestrator.md`) allow several `pf-agt-code-explorer` and
  `pf-agt-coder` runs at once on different repositories. A stop check for agent A would see
  agent B's changes in B's repository as "changes outside A's scope".

Three ways to capture the baseline:

### Option A: automatic, by a `SubagentStart` hook

A `SubagentStart` hook in `.claude/settings.json` (matcher `pf-.*`) snapshots every
repository and writes it to a state file named after `agent_id`. The `SubagentStop` hook
for the same `agent_id` loads it and compares.

- Pro: no step for the main session to forget.
- Con: depends on undocumented points 2 and 3 above (it must run before the first tool
  call). If the snapshot is taken late, an early write is absorbed into the baseline and
  never reported.
- Con: attribution under parallelism (below).

### Option B: the main session records the baseline before it delegates

The main session runs the snapshot command (a script in this repository, read-only apart
from its state file) immediately before each delegation and writes the allowed scope next
to it, for example `.claude/scope/<run-label>.json` with the repositories and file
globs from the brief. The `SubagentStop` hook loads the most recent record whose
`agent_type` matches.

- Pro: does not depend on undocumented ordering; the baseline provably predates the agent.
  It also solves the scope problem for `pf-agt-coder`, because the brief's file list is
  written by the one party that has it.
- Con: relies on the main session doing it every time, and a record keyed by `agent_type`
  is ambiguous when two agents of the same type run at once (two `pf-agt-coder` runs on
  different repositories). Restricting the comparison to the repositories named in the
  record reduces this, and serial runs remove it.
- Con: `.claude/` is not writable by agents (`coder_guard.py`, `tests_only.py`), which is
  what makes the record trustworthy; the main session must not delegate a write into it.

### Option C (recommended): B for the baseline, A as a cross-check

The main session records baseline and scope (B). A `SubagentStart` hook (A) also snapshots
and the stop hook flags any difference between the two snapshots as `late baseline`. That
turns the undocumented ordering from a silent risk into a visible warning, and the
agent-specific scope still comes from the brief.

## Stop hook behavior

Compute `after` for each repository the same way as the baseline, then
`changed = diff(baseline, after)` (paths added, removed, or whose hash changed, plus a
moved `HEAD`).

1. Drop paths that match the repository's ignored build output only if they are ignored by
   the repository's own `.gitignore` (they already do not appear in porcelain output). Add
   no private ignore list: a hidden allowance is how a check stops checking.
2. Compare `changed` with the agent's allowed change set (table above).
3. If there are violations:
   - `pf-agt-coder`: return `decision: "block"` with the list, so the agent can revert its own
     stray edit by editing the file back, or the owner reverts it (`pf-agt-coder` has no git writes).
   - `pf-agt-tester` and the read-only agents: they cannot repair a stray write (a tester may
     not edit production code and a reader has no write tool), so blocking would only
     loop. Block once; on the next `SubagentStop` (`stop_hook_active` is `true`), let the
     agent stop and instead write the violation to a report file and return a
     `systemMessage` so the main session sees it. The main session then decides.
   - Never auto-revert from the hook: it would destroy work the owner may want to inspect.
4. If the baseline is missing (no record, or `late baseline` mismatch), fail closed for
   mutating agents: report `scope check inconclusive`, not success.
5. Exit 0 and no output when there are no violations.

## Parallelism rule that makes the check sound

The check is exact only when the changes it sees belong to one agent. The orchestrator rules (`.agents/roles/pf-agt-orchestrator.md`) already forbid two agents on the same repository at once. Add one more
constraint when this is implemented: a read-only agent that runs in parallel with a
mutating agent has an **inconclusive** result for any repository the mutating agent also
touched, because the two change sets cannot be separated. The hook records the set of
active `agent_id` values at start and stop to detect that overlap.

## Implementation sketch

- `.claude/hooks/scope_snapshot.py`: writes the snapshot (repositories from the checkouts
  under `modules/`, plus `postman/`, `improvements/`, and the root), using only read-only
  Git commands and `git hash-object`.
- `.claude/hooks/scope_check.py`: the `SubagentStop` hook; loads baseline and scope,
  applies the table, and returns the block or the `systemMessage`.
- `.claude/settings.json`: registers `SubagentStart` and `SubagentStop` with matcher
  `pf-.*`. This file does not exist today; adding it is a separate, user-approved change
  because it affects every session.
- Tests under `.claude/hooks/tests/`, using temporary Git repositories: a dirty baseline
  that is edited again, a commit made by the agent, an untracked file, a symlink into
  production code, a missing baseline, and the parallel-overlap case.

## Cost and risk

No infrastructure and no recurring cost: one short Python script per agent stop, a few
`git status` calls. The risk is false confidence, which is why the proposal fails closed
when it cannot attribute a change and says so rather than reporting success.

## Decisions for the owner

1. Option B or C for the baseline.
2. Whether to add a project `.claude/settings.json` (it is also where session-wide hooks
   would live).
3. Whether to serialize mutating agents with any concurrent agent, which makes the check
   exact, or to accept `inconclusive` results during parallel runs.
