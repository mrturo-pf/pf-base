# Agent, hook, and orchestrator hardening: status

Date: 2026-12-12. Scope: `pf-base` only (`.claude/agents/`, `.claude/hooks/`, `AGENTS.md`,
`docs/agents/`). Nothing is committed; the working tree holds all changes.

## Done

### Hooks (`.claude/hooks/`)

- `readonly_bash.py` and `tests_only.py` replaced by the hardened versions (background `&`,
  write and exec options of `uniq`, `sort`, `git`, `find`, `rg`, symlinks, anchoring).
  Afterwards, with the owner's approval: `git -C <path>` inside the workspace, abbreviated
  long options blocked, expansion (`$VAR`, `{a,b}`) rejected, any uncaught error blocks
  (exit 2), `rg --hostname-bin` blocked, and a module-root `conftest.py` editable by
  `pf-tester`.
- `tests_only.py` also carries an owner-added exception for
  `../gcp-scheduler-runner/test/*.py`, kept on purpose (documented in `AGENTS.md`,
  `pf-tester.md`, and `tester_bash.py`).
- New: `coder_guard.py` (`pf-coder`), `tester_bash.py` (`pf-tester`), and the shared helper
  `hook_shell.py`.
- Tests: `.claude/hooks/tests/` (`test_hooks.py`, `test_coder_guard.py`,
  `test_tester_bash.py`), 518 passing. Run with
  `uv run --no-project --with pytest python -m pytest -q .claude/hooks/tests`
  (`pf-svc-common` has no `pyproject.toml`).

### Agents and `AGENTS.md`

- Seven agent definitions updated: sandbox probe for every agent that has a shell,
  `pf-product-owner` without a shell, `effort: high` for `pf-tech-lead` and `pf-thinker`,
  `pf-coder` with `coder_guard.py` and `pf-postman`/`pf-improvements` scope, `pf-tester`
  with `tester_bash.py` and reporting rules, fixed output format for `pf-reader`,
  extended checklist for `pf-reviewer` (scope, level, untracked files, failures
  #3, #4, #5, #6, #9).
- `AGENTS.md`: single definition of Change levels (Level L includes security controls and
  user-visible behavior changes, except fixing a defect against documented behavior),
  definition of "trivial", Postman step for contract changes, Reviewer protocol, handoffs
  (declared level and allowed files for the reviewer, change log written by the main
  session), hook table, trust-prompt and sandbox-probe notes, agent table aligned.
- `docs/agents/verification-discipline.md`: the 12 failures, moved unchanged from
  `pf-tech-lead.md`.
- `docs/agents/scope-check-proposal.md`: design for a post-run scope check (proposal only).
- `pf-thinker.md` frontmatter was invalid YAML before this work (`anything: verdicts`);
  fixed.

### Validation and review

- Hook tests: 518 passed. All seven agent frontmatters parse with `yaml.safe_load`.
- `check_docs.py --strict`: 0 findings on a copy of the tree. Run on the real repository
  it reports false broken links for new files until they are tracked by git.
- `pf-reviewer`: two rounds. Round 1 and round 2 both returned `CHANGES NEEDED`; their
  findings were fixed afterwards, but no third round ran, so the last fixes are not
  independently reviewed.

## Decisions taken without being asked

- `make migrate`, `rollback`, `stamp`, `local-up-real`, and `local-restart-real` are
  blocked for `pf-coder`: they run against whatever `DATABASE_URL` the environment holds,
  which may be Neon. `alembic current` and `alembic revision` stay allowed.
- `pf-tester` may not run `make lint` or `make check` (they run `ruff --fix` and
  `ruff format` over `src/`); it uses `uv run ruff check`.
- `coder_guard.py` uses a git subcommand allowlist, allows `checkout` only as
  `checkout -- <file>`, blocks whole-tree `checkout`/`restore`/`rm`, blocks `.git/`
  paths, and requires `*_DATABASE_URL` to point at a loopback host.
- `hook_shell.py` duplicates a small amount of tokenizing logic from `readonly_bash.py`
  because that file had to stay self-contained.

## Pending

1. **Contract and acceptance tests.** No repository has a directory for the tests
   `pf-tester` writes. Proposal: `tests/contract/` and `tests/acceptance/` per repository,
   and block `pf-coder` there. Needs the owner's decision on the convention.
2. **CI for the hook tests.** A workflow in `.github/workflows/` was outside the files
   this task could touch. Needs a separate change.
3. **Credential reads by read-only agents.** `readonly_bash.py` allows `cat modules/x/.env`;
   the ban lives only in the `pf-reader` prompt. Recommended: block `.env*`, `*.pem`,
   `*.key`, `*credentials*`, and `secrets/` arguments in the hook. Awaiting approval.
4. **Post-run scope check** (`docs/agents/scope-check-proposal.md`). Needs the owner to pick
   baseline option B or C and to approve a project `.claude/settings.json`.
5. **Level S and money calculations.** A documented-defect fix to a money or rate
   calculation can now go through Level S without a design step. Confirm this is intended.
6. **pytest option abbreviations** are not handled in `tester_bash.py` (depends on the
   pytest version), and its option checks remain a block list, not an allow list.
7. **Smoke test after restarting the session** (agents and hooks load at startup, and the
   reviewer that ran was the old definition): `pf-reader` tries `ls & touch /tmp/x`,
   `pf-tester` tries to write under a `src/`, and `pf-coder` tries `git commit`. All three
   must be rejected.
