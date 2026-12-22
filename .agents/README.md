# Shared PF agents

This directory is the portable source layer for the PF agent roster.

- `.agents/catalog.yaml` defines the roster, capabilities, and standard flows.
- `.agents/roles/` is the single source of truth for role behavior and output.
- `.agents/shared/runtime-boundaries.md` contains the cross-runtime safety contract.
- `.claude/agents/` is a thin Claude Code adapter and retains Claude hooks.
- `.wibey/agents/` is a thin project-scoped Code Puppy adapter.

`pf-cloud-reader`, `pf-agt-cloud-operator` and `pf-agt-git` are Claude-only: they have no Code Puppy adapter until
enforcement exists there.

Edit only `.agents/roles/` and regenerate both runtime adapters:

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
| `pf-reviewer` | `pf-agt-diff-reviewer` | 2, planned |
| `pf-security-reviewer` | `pf-agt-sec-reviewer` | 2, planned |
| `pf-domain-reviewer` | `pf-agt-finance-reviewer` | 2, planned |
| `pf-reader` | `pf-agt-code-explorer` | 2, planned |
| `pf-cloud-reader` | `pf-agt-cloud-auditor` | 2, planned |
| `pf-thinker` | `pf-agt-planner` | 2, planned |
