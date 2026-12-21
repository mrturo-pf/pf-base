# Shared PF agents

This directory is the portable source layer for the PF agent roster.

- `.agents/catalog.yaml` defines the roster, capabilities, and standard flows.
- `.agents/roles/` is the single source of truth for role behavior and output.
- `.agents/shared/runtime-boundaries.md` contains the cross-runtime safety contract.
- `.claude/agents/` is a thin Claude Code adapter and retains Claude hooks.
- `.wibey/agents/` is a thin project-scoped Code Puppy adapter.

`pf-cloud-reader`, `pf-cloud-operator` and `pf-git` are Claude-only: they have no Code Puppy adapter until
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
