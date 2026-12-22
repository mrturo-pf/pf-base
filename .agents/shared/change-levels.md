# Change levels

This is the single definition of the levels; agent definitions refer to it and do not
restate it.

| Level | Definition |
| --- | --- |
| S | One repository, no Level L trigger, no design needed, and no change to a money or rate calculation |
| M | One repository, no Level L trigger, and a design is needed before implementation; a change to a money or rate calculation is at least Level M, even when it fixes a documented defect |
| L | Any of: a database schema change; a change to a public HTTP or integration contract; a security control (authentication, authorization, a trust boundary, secret handling); a destructive or irreversible operation; a user-visible behavior change, other than fixing a defect against behavior the repository already documents (the brief cites it as `path:line`); more than one repository |

A change that triggers any Level L item is Level L regardless of its size. A reviewer who
finds that a lower-level change triggers one says so, and the user re-levels it.

A Level S change is **trivial**, and may skip `pf-agt-diff-reviewer`, only when it consists
exclusively of the categories that need no artificial tests in the last bullet of
[Shared rules](../../AGENTS.md#shared-rules): documentation-only, formatting-only, mechanical refactors,
and generated files.
