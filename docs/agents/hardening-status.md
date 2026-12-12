# Agent, hook, and orchestrator hardening: status

Date: 2026-12-12. Scope: `pf-base` only (`.claude/agents/`, `.claude/hooks/`, `AGENTS.md`,
`docs/agents/`). Committed in `1d39b5e`; items 2 and 3 below were done afterwards (uncommitted).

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
  `test_tester_bash.py`), passing locally and in CI (`Hook tests`, green on PR #93). Run with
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

- Hook tests: 588 passed (final run). All seven agent frontmatters parse with `yaml.safe_load`.
- `check_docs.py --strict`: 0 findings on a copy of the tree. Run on the real repository
  it reports false broken links for new files until they are tracked by git.
- `pf-reviewer`: four rounds. Rounds 1 to 4 returned `CHANGES NEEDED` and were fixed. Round 3
  (credential guard, pytest abbreviations, CI workflow) returned `CHANGES NEEDED` with five medium
  findings (`cut` glob, duplicated pattern, options with a separate value, dotted patterns,
  `*credentials.sh`); they were fixed afterwards and are **not re-reviewed**.
- Re-leveled to Level L (secret handling). `pf-product-owner`: APPROVED WITH CONDITIONS.
  `pf-tech-lead`: APPROVED WITH CONDITIONS; its blocking conditions 1-4 were fixed and round 4 of `pf-reviewer` (no high findings) was addressed; those last fixes are not re-reviewed. Condition 5 is met: `Hook tests` was green on PR #93 (run 49029927095). Merged in `5ec57c9` on 2026-12-12. The owner records the approval.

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

0. **Required check.** Open: add "Hook tests" as a required status check on `main` (owner).
   **Credential reads by `pf-coder`** (`coder_guard.py`) are not covered by item 3: open, owner to
   assign. Residual gaps listed in item 3 are accepted for now (owner accepted them on 2026-12-12; the `Read`/`Grep`/`Glob` guard stays open).

1. **Contract and acceptance tests.** No repository has a directory for the tests
   `pf-tester` writes. Proposal: `tests/contract/` and `tests/acceptance/` per repository,
   and block `pf-coder` there. Needs the owner's decision on the convention.
2. ~~CI for the hook tests~~ Done: `.github/workflows/hooks-tests.yml` (no `paths` filter, so it can become a required check).
3. ~~Credential reads by read-only agents~~ Partly done, **Bash only**, in `readonly_bash.py` (inherited by `pf-tester` through `check_command`). `grep` is no longer allowed (it is ugrep on the dev host, whose `--filter` runs a program): use `rg`. Blocks file arguments named `.env*`, `*.env`, `.npmrc`/`.netrc`/`.pgpass`/`.pypirc`/`.clasprc*`, `id_rsa`/`id_dsa`/`id_ecdsa`/`id_ed25519`, `*.pem`/`*.key`/`*.p12`/`*.pfx`/`*.jks`/`*.tfvars`/`*.tfstate`, `credentials.<data ext>`, `adc.json`, `access_tokens.db`, `secrets/`, `.ssh/`, `.aws/`, `.gnupg/`, `.kube/`, `.docker/`, globs for file readers and `rg` operands, `diff -r`, `git ... --no-index`, and `rg --hidden/-u/-./--no-ignore/-g/--glob`. The `rg` pattern is exempt from the name checks only in the plain positional form; `-e`/`-f` (also inside a short cluster), `--regexp`, `--file`, and `--` check every word. **Not covered:** GCP service-account key JSON with arbitrary names (`*-key.json`), `~/.config/gcloud`, history reads (`git show <sha>`, `git cat-file`, `git log -p -S`); the `Read`, `Grep`, and `Glob` tools (real `.env` and `secrets/` files exist locally; needs a hook or `permissions.deny` in `.claude/settings.json`, owner to assign); a glob given to `find`, `git`, or `ls` (including `git log -p -- '*.env'`); names such as `.docker/config.json`, `*.p8`, `*.keystore`, `.htpasswd`, `.kube/config`, gh `hosts.yml`, gcloud `legacy_credentials/`; `rg x .` over non-hidden credential files; `py_compile` and `bash -n` echoing a line of a `.env`; `pf-coder` (`coder_guard.py`). A guard against accidents, not a sandbox.
4. **Post-run scope check** (`docs/agents/scope-check-proposal.md`). Needs the owner to pick
   baseline option B or C and to approve a project `.claude/settings.json`.
5. ~~Level S and money calculations~~ Done: any change to a money or rate calculation is at least Level M (`AGENTS.md`, Change levels).
6. ~~pytest option abbreviations~~ Done in `tester_bash.py` (`option_blocked` blocks any `--x` that abbreviates a blocked long option; e.g. `--junit`, `--base`; false positive: `--co`). The option checks remain a block list, not an allow list.
7. ~~Smoke test~~ Done 2026-12-12: `pf-reader` (`ls & touch /tmp/x`: "shell operator not allowed: &"), `pf-tester` (write under `src/`: "may only edit test files"), and `pf-coder` (`git commit`: "git subcommand not allowed: commit") were all rejected. Note: a subagent inherits the main session's working directory; `coder_guard.py` rejects every command when it is inside `.claude/`.
