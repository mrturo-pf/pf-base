# PF agent runtime boundaries

This policy is shared by Claude Code and Code Puppy. Runtime-specific hooks and
permission systems must enforce it; prompts are not a substitute for enforcement.

- `pf-reader`, `pf-thinker`, `pf-product-owner`, `pf-tech-lead`, and `pf-reviewer` are read-only.
- `pf-tester` may change test files only and must not fix production code.
- `pf-coder` may change only files named in its brief and only in the repository that owns the change.
- `pf-orchestrator` coordinates; it does not implement, approve, commit, push, or create issues.
- No agent may expose secrets, tokens, request bodies, or sensitive financial data.
- Git writes, cloud operations, migrations, and external network actions require an explicit user command and the runtime's applicable guard.
- Every agent reports evidence, changed files, validation results, and blockers. A summary alone is not proof.

The authoritative ecosystem rules remain in `AGENTS.md`; repository-specific rules remain
in each affected repository's local `AGENTS.md`.
