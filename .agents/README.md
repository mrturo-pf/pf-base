# Shared PF agents

This directory is the portable source layer for the PF agent roster.

- `.agents/catalog.yaml` defines the roster, capabilities, and standard flows.
- `.agents/roles/` is the single source of truth for role behavior and output.
- `.agents/shared/runtime-boundaries.md` contains the cross-runtime safety contract.
- `.claude/agents/` is a thin Claude Code adapter and retains Claude hooks.
- `.code_puppy/agents/` holds the Code Puppy adapters (JSON, the only project format Code Puppy 0.1.85 loads); `.wibey/agents/` is the older Markdown adapter, which Code Puppy does not load (kept by owner decision 2026-12-25; Wibey use is unverified).

`pf-agt-cloud-auditor`, `pf-agt-cloud-operator` and `pf-agt-git` are Claude-only: they have no Code Puppy adapter until
enforcement exists there.

The owner edits `.agents/` (roles, shared rules, catalog); `pf-agt-coder` cannot, because everything under it is a guard file. Regenerate both runtime adapters after changing a role's header or tools:

```bash
python3 scripts/sync-agents.py
```

The adapters contain only frontmatter, permissions, and a pointer to the canonical
role. Claude's hooks stay in `.claude/`; Code Puppy must enforce the same boundaries
through its own tool permissions. Do not edit adapters by hand.

The orchestrator flow is shared as data in `catalog.yaml`; the runtime-specific way to
invoke a child agent remains an adapter concern.

## Agent names (IMP-061)

Agent names move to the `pf-agt-*` prefix in two phases. Phase 1 renamed eight agents by adding
the prefix; phase 2 renames the other six and gives them role-and-object names. Historical records
still use the old names; this table is how to read them.

| Old name | Current or planned name | Phase |
| --- | --- | --- |
| `pf-orchestrator` | `pf-agt-orchestrator` | 1, done |
| `pf-architect` | `pf-agt-architect` | 1, done |
| `pf-product-owner` | `pf-agt-product-owner` | 1, done |
| `pf-tech-lead` | `pf-agt-tech-lead` | 1, done |
| `pf-tester` | `pf-agt-tester` | 1, done |
| `pf-coder` | `pf-agt-coder` | 1, done |
| `pf-git` | `pf-agt-git` | 1, done |
| `pf-cloud-operator` | `pf-agt-cloud-operator` | 1, done |
| `pf-reviewer` | `pf-agt-diff-reviewer` | 2, done |
| `pf-security-reviewer` | `pf-agt-sec-reviewer` | 2, done |
| `pf-domain-reviewer` | `pf-agt-finance-reviewer` | 2, done |
| `pf-reader` | `pf-agt-code-explorer` | 2, done |
| `pf-cloud-reader` | `pf-agt-cloud-auditor` | 2, done |
| `pf-thinker` | `pf-agt-planner` | 2, done |
