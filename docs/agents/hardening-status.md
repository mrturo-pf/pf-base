# Agent, hook, and orchestrator hardening: status

Date: 2026-12-12. Scope: `pf-base` only (`.claude/agents/`, `.claude/hooks/`, `AGENTS.md`,
`docs/agents/`). The first hardening was committed in `1d39b5e` and `c62df62` and merged in PR #93 (`5ec57c9`); the CI record is PR #94. Improvement C (credential read guard, Level L; item 3 and the review record) is on branch `feat/credential-read-guard`.

## Done

### Hooks (`.claude/hooks/`)

- `readonly_bash.py` and `tests_only.py` replaced by the hardened versions (background `&`,
  write and exec options of `uniq`, `sort`, `git`, `find`, `rg`, symlinks, anchoring).
  Afterwards, with the owner's approval: `git -C <path>` inside the workspace, abbreviated
  long options blocked, expansion (`$VAR`, `{a,b}`) rejected, any uncaught error blocks
  (exit 2), `rg --hostname-bin` blocked, and a module-root `conftest.py` editable by
  `pf-tester`.
- Hardening and friction fixes (2026-12-13, from `.claude_tmp/agent-blocks-analysis.html`):
  `tester_bash.py` now matches documented commands by bare program name (a path such as
  `modules/x/tests/make` is refused, closing the chain with `tests_only.py` allowing any file under
  `tests/`); `readonly_bash.py` also treats `key.json`, `*-key.json` and `*_key.json` (not `monkey.json`), `*.p8`, `*.keystore` and `.htpasswd` as
  credentials, says "glob" when a glob is the reason, and allows read-only `git -C` on the sibling
  `../gcp-scheduler-runner` checkout. `settings.local.json` (gitignored, so a per-machine change, not in the diff) no longer allows `gh run *` or `git rm *`. `git -C` accepts a single `-C` (it is cumulative in git); `pf-tester` gets no read access to the runner. Accepted risk: git in `../gcp-scheduler-runner` honours that checkout's `.git/config` (`core.fsmonitor`, `diff.external`, and `.gitattributes` textconv drivers).
  Not changed: `agent_type` checks in the other hooks (leakage between agents not probed live).
- `tests_only.py` also carries an owner-added exception for
  `../gcp-scheduler-runner/test/*.py`, kept on purpose (documented in `AGENTS.md`,
  `pf-tester.md`, and `tester_bash.py`).
- New: `coder_guard.py` (`pf-coder`), `tester_bash.py` (`pf-tester`), and the shared helper
  `hook_shell.py`.
- Tests: `.claude/hooks/tests/` (`test_hooks.py`, `test_coder_guard.py`,
  `test_tester_bash.py`), passing locally and in CI (`Hook tests`). Run with
  `uv run --no-project --with pytest python -m pytest -q .claude/hooks/tests`
  (`pf-svc-common` has no `pyproject.toml`).

### Agents and `AGENTS.md`

- Seven agent definitions updated: sandbox probe for every agent that has a shell,
  `pf-product-owner` without a shell, `effort: high` for `pf-tech-lead` and `pf-thinker` (lowered to `medium` later, commit `3489fe7`),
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
- `pf-reviewer` on the first hardening (PR #93): four rounds. Rounds 1 to 4 returned `CHANGES NEEDED` and were fixed. Round 3
  (credential guard, pytest abbreviations, CI workflow) returned `CHANGES NEEDED` with five medium
  findings (`cut` glob, duplicated pattern, options with a separate value, dotted patterns,
  `*credentials.sh`); they were fixed afterwards and are **not re-reviewed**.
- Re-leveled to Level L (secret handling). `pf-product-owner`: APPROVED WITH CONDITIONS.
  `pf-tech-lead`: APPROVED WITH CONDITIONS; its blocking conditions 1-4 were fixed and round 4 of `pf-reviewer` (no high findings) was addressed; those last fixes are not re-reviewed. Condition 5 is met: `Hook tests` was green on PR #93 (run 49029927095). Merged in `5ec57c9` on 2026-12-12. The owner approved it on 2026-12-12 and merged PR #93.

## Decisions taken without being asked

- `make migrate`, `rollback`, `stamp`, `local-up-real`, and `local-restart-real` are
  blocked for `pf-coder`: they run against whatever `DATABASE_URL` the environment holds,
  which may be Neon. `alembic current` and `alembic revision` stay allowed.
- `pf-tester` may not run `make lint` or `make check` (they run `ruff --fix` and
  `ruff format` over `src/`); it uses `uv run ruff check`.
- `coder_guard.py` uses a git subcommand allowlist (since 2026-12-12 it includes commit, push,
  branch, switch, checkout, merge, rebase, tag, stash, fetch, pull, reset, cherry-pick, revert,
  delegated by the orchestrator on an explicit user command; `--no-verify`, `reset --hard`,
  force/delete/mirror/prune pushes, `config`, and `remote` stay blocked), blocks whole-tree `checkout`/`restore`/`rm`, blocks `.git/`
  paths, and requires `*_DATABASE_URL` to point at a loopback host.
- `hook_shell.py` duplicates a small amount of tokenizing logic from `readonly_bash.py`
  because that file had to stay self-contained.

## Pending

0. ~~Required check~~ Done 2026-12-12: "Hook tests" is a required status check on `main` of `pf-base` (GitHub setting; `Hook tests` was green on PR #93, run 49029927095).

1. ~~Contract and acceptance tests~~ Done (improvement A, `contract-test-convention`, Level L): the convention is in `AGENTS.md` (Contract and acceptance tests) and `coder_guard.py` blocks `pf-coder` writes to `modules/*/tests/contract/` and `modules/*/tests/acceptance/` (Edit/Write tools, redirections, file-writing commands, `git checkout|restore|rm|mv`, including `git -C`); reading and running them stays allowed and `pf-tester` is unaffected (`tests_only.py` already allows `modules/*/tests/`). Pathspec magic and `--pathspec-from-file` on those git subcommands fail closed. A guard against accidents, not a sandbox: the control for a deliberate change is the `pf-reviewer` diff check.
   - **Known gaps (accepted by the owner on 2026-12-12):** ancestors of the folders (`rm -r tests`, `git checkout -- tests`); a glob whose wildcard sits in the protected name (`rm tests/contr*/a.py`); `find -delete` and `find -exec rm`, `xargs rm`, `unlink`, `shred`, `patch`, `awk -i inplace`, `curl -o`, `wget -O`, `tar -x -C`, `unzip -d`; `pushd` (only `cd` moves the base); a program started by an allowed command (`python3 -c`, a test run). Deliberate over-block: `cp tests/contract/a.py src/x.py` (a copy out has a writer verb); read with `cat`.
   - **Live probe (2026-12-12, synthetic `modules/zz-probe/`, deleted afterwards):** `pf-coder` was refused with the rule's own message ("belong to pf-tester") for the Write tool, `echo > ...` and `rm` on `tests/contract/`; controls: `cat` of the canary (which still existed), a Write to `tests/` outside the two folders, and the pytest command (allowed by the hook; it failed only because the system `python3` has no pytest, a Python message, not a hook one). `pf-tester` wrote to `tests/contract/` and `tests/acceptance/` successfully. **Residual shown, not hidden:** `python3 -c "open(...,'w')..."` by `pf-coder` was not blocked and created a file in `tests/contract/`. Not probed live: `git -C ... rm` (covered by unit tests).
   - **Control for deliberate changes:** a change to a contract test by `pf-tester` without the owner's approval recorded in the brief is caught only by the `pf-reviewer` diff check; no hook enforces the approval.
   - **Existing file outside the convention (owner to decide):** `modules/pf-svc-user/tests/test_contract.py` exists already and is not protected; `pf-svc-user` either moves it into `tests/contract/` in its first related improvement or keeps it as a unit-level file.
   - **Not done:** no module `AGENTS.md` edited and no folder created; each module documents the folders when its first improvement creates them, and checks then that its test runner, lint and coverage gates discover `tests/contract` and `tests/acceptance` (pytest `testpaths`, the `pf-sheets` test glob).
2. ~~CI for the hook tests~~ Done: `.github/workflows/hooks-tests.yml` (no `paths` filter, so it can become a required check).
3. ~~Credential reads~~ Done as a best-effort guard (improvement C, `agent-credential-read-guard`, Level L); a guard against accidents, not a sandbox.
   - **Bash** (`readonly_bash.py`, `credential_problem`; inherited by `pf-tester` through `check_command`, and called first in `coder_guard.py` for `pf-coder`): blocks file arguments named `.env*`, `*.env`, `.npmrc`/`.netrc`/`.pgpass`/`.pypirc`/`.clasprc*`, `id_rsa`/`id_dsa`/`id_ecdsa`/`id_ed25519`, `*.pem`/`*.key`/`*.p12`/`*.pfx`/`*.jks`/`*.tfvars`/`*.tfstate`, `credentials.<data ext>`, `adc.json`, `access_tokens.db`, anything under `secrets/`, `.ssh/`, `.aws/`, `.gnupg/`, `.kube/`, `.docker/`, globs for file readers and `rg` operands, `diff -r`, `git ... --no-index`, and `rg --hidden/-u/-./--no-ignore/-g/--glob`. `grep` is not allowed for read-only agents (it is ugrep on the dev host, whose `--filter` runs a program); for `pf-coder` the recursive forms of the grep family (`grep -r/-R/-d recurse`, `egrep`, `fgrep`, `ugrep`, `rgrep`) are blocked and a glob given to a grep is checked: use `rg`. `rg -g/--glob/--hidden` is also blocked for `pf-coder`; no documented flow in the module guides or Makefiles uses it. The `rg` pattern is exempt from the name checks only in the plain positional form. `pf-coder` also has its redirected reads (`< file`) checked. Bash is stricter than `Read`: `cat secrets/README.md` stays blocked.
   - **`Read`, `Grep`, `Glob`** (`.claude/settings.json`, `permissions.deny`, one `Read(...)` rule per entry, with `!` carve-outs for `.env.example/.sample/.template` and `secrets/README.md`, `.gitignore`, `*.example`). `test_settings_guard.py` keeps the deny rules and the Bash guard in step; it is a drift check, not proof of enforcement.
   - **Acceptance matrix (2026-12-12, synthetic canary files only, deleted afterwards).** Baseline without the rules, from `pf-product-owner`: every `Read` of a canary file returned its canary, including a nested file under `secrets/`; a direct-path `Grep` did; a directory `Grep` over a folder that git does not ignore returned a canary from a credential-named file; `Glob secrets/*` listed the real names. With the rules: `Read` was denied (message from the permission settings) for the main session, `pf-product-owner`, `pf-coder` and `pf-tester`, including the nested file and `~/.ssh/<nonexistent>` (a control path outside the deny list said "file does not exist"); the direct-path `Grep` was denied and the directory `Grep` no longer returned the canary-named file (`pf-product-owner`, the only agent whose tools included `Grep` and `Glob` in that session); `Glob` no longer listed it; the controls (`secrets/README.md`, `.env.example`, a normal file) stayed readable. Bash: `cat` of the canary files was refused for `pf-coder` (`coder_guard`: credential rule) and `pf-tester` (`tester_bash`), as was `grep -rn` for `pf-coder`; the `cat` of `.env.example` ran.
   - **Depth probe (main session, after switching every slash-less rule to `**/`):** `Read` was denied for `.env*`, `*.pem` and `*.env` three directories deep and for a root `.env*`; a nested `.env.example` and a normal file stayed readable.
   - **Not shown:** `pf-reader` could not be exercised (its own prompt forbids reading `.env`-named files, even synthetic ones); its Bash path is covered by the hook tests. `Grep` and `Glob` were exercised only by `pf-product-owner`. The follow-up probes below closed the `~/.aws`, `~/.config/gcloud`, `Edit`/`Write` and `git -C ... rm` items.
   - **Known gaps, accepted by the owner:** the main session's Bash is covered by the `Read` rules only for commands Claude Code recognises as file readers (`cat`, `sed`, `rg` and `awk` were refused on a synthetic file) and not for programs (`python3 -c`, scripts); `Glob secrets/*` over-blocks (it also hides `README.md`); `rg <directory>` can still read a credential-named file that git does not ignore (shown with `pf-coder`; real `.env` files are ignored); `find -exec cat`, a glob given to a command that is not a file reader (`awk 1 .e*`), `python -c` and scripts, `cd secrets && cat`, `uv run --env-file`, `sed -n p .env`; history reads (`git show <sha>`, `git cat-file`, `git log -p -S`); a glob given to `find`, `git`, or `ls`; GCP service-account key JSON with other names (`key.json`, `*-key.json`, `*_key.json` and `serviceAccountKey.json` are now covered), `legacy_credentials/`, gh `hosts.yml`; `py_compile` and `bash -n` echoing a line of a `.env`. `cp .env.example .env` as a typed command is blocked for `pf-coder`; the documented `make env-write` and `make local-up` are unaffected (checked by `pf-reader` in the module Makefiles and guides).
   - **Follow-up probes (2026-12-12, main session and `pf-coder`, synthetic files deleted afterwards):** the `Edit` and `Write` tools were refused on a credential-named file by the existing `Read` rules ("covered by a Read deny rule ... cannot be written / edited"), so no separate `Edit`/`Write` rules are needed; the file stayed unchanged and a `Write` to a normal file worked. `Read` of a nonexistent path under `~/.aws` and under `~/.config/gcloud` was refused as denied, while a control path under `~/.config` said "file does not exist". `pf-coder` was refused by the contract rule for `git -C <dir> rm|restore|mv` on a `tests/contract/` file, and `git -C <dir> rm` on a normal test file went through the hook (a git error, not a hook message). A probe of `python3 -c` reading a credential-named file from the main session was refused by the auto-mode classifier before running, so it is untested and not counted as evidence.
   - **Review record (improvement C, separate from the PR #93 rounds above).** `pf-reviewer` round 1: CHANGES NEEDED, 3 medium (slash-less rules only assumed to match at depth; recursive-grep block covered only `grep`; `rg -g` friction for `pf-coder`) and 5 low (AGENTS.md wording, matcher case shallower than the live result, a test passing for a generic reason, stale item 4, `grep X .e*`); all fixed. Round 2 (whole `.claude/` diff, including the untracked `settings.json` and `test_settings_guard.py`): READY, 3 low; the abbreviation one (`grep --recurs`) was fixed, the other two are this record (required-check evidence) and the unproven `!` semantics beyond the probed paths. `pf-product-owner` recommendation gate: APPROVED WITH CONDITIONS (all met). `pf-tech-lead` recommendation gate: APPROVED WITH CONDITIONS; acceptance gate: APPROVED WITH CONDITIONS (blocking: this record, and a green `Hook tests` run on the PR). `Grep`/`Glob` were probed only by `pf-product-owner`; `~/.aws/**` and `~/.config/gcloud/**` and `pf-reader` were not probed.
4. **Post-run scope check** (`docs/agents/scope-check-proposal.md`). Deferred, not dropped (owner confirmed on 2026-12-12; the interim control is `git status` plus the `pf-reviewer` diff check). Needs the owner to pick
   baseline option B or C; the project `.claude/settings.json` now exists (improvement C), so only
   its hook entries would be added.
5. ~~Level S and money calculations~~ Done: any change to a money or rate calculation is at least Level M (`.agents/roles/pf-orchestrator.md`, Change levels; moved to the adapter from `AGENTS.md` on 2026-12-12, then to the canonical role).
6. ~~pytest option abbreviations~~ Done in `tester_bash.py` (`option_blocked` blocks any `--x` that abbreviates a blocked long option; e.g. `--junit`, `--base`; false positive: `--co`). The option checks remain a block list, not an allow list.
7. ~~Smoke test~~ Done 2026-12-12: `pf-reader` (`ls & touch /tmp/x`: "shell operator not allowed: &"), `pf-tester` (write under `src/`: "may only edit test files"), and `pf-coder` (`git commit`: "git subcommand not allowed: commit") were all rejected. Note: a subagent inherits the main session's working directory; `coder_guard.py` rejects every command when it is inside `.claude/`.
8. ~~Hook scoping~~ Done 2026-12-12 (fix), with residuals below.
   - **Finding:** hooks declared in an agent's frontmatter apply to the whole session. With `claude --agent pf-orchestrator` as the main session, `readonly_bash.py` also fired on the Bash calls of `pf-coder` and `pf-tester`, on top of their own hooks. A `pf-coder` probe of `python3 --version` was rejected by `readonly_bash.py`, so `pf-coder` could not run tests or git writes and the orchestrator could not delegate commit or push to it.
   - **Fix:** `readonly_bash.py` reads `agent_type` from the hook payload; when it is a non-empty string outside the read-only set (`pf-orchestrator`, `pf-reader`, `pf-thinker`, `pf-reviewer`, `pf-tech-lead`), the hook returns 0 and that agent's own hook decides. A missing, empty, or non-string `agent_type` still gets the full check (fail closed). Second probe after the fix: `python3 --version` was allowed for `pf-coder` and `gh --version` was still rejected by `coder_guard.py`; this also confirmed that `agent_type` exists in the payload.
   - **Git writes:** `.claude/settings.json` gained `permissions.ask` for `git commit` and `git push` (with and without `-C`), so every commit or push prompts the user. Limits: the patterns do not match `git --no-pager commit` or `git -c x=y commit`, and `ask` does not stop an agent whose own hook allows git writes (`pf-coder`).
   - **Tests:** new `test_git_writes_blocked.py` and `test_readonly_bash_agent_type.py`; the hook suite passes: 807 passed.
   - **Residual:** the sub-agent hook layering depends on `agent_type` being present in the payload; a session started without `--agent` has no hooks at all; who made commit `bd717ad` is unknown (not attributable from the commit).
   - **Superseded 2026-12-13:** `pf-coder` may now edit `.claude/` and `improvements/records/` and name them in commands (owner decision). `coder_guard.py` still refuses Edit/Write, redirections and file-writing commands (`cp`, `mv`, `rm`, `sed -i`, `git rm|mv|restore|checkout`, ...) on the guard files (`GUARD_FILES`: `settings*.json`, `agents/pf-coder.md`, `hooks/coder_guard.py`, `readonly_bash.py`, `hook_shell.py`, and `hooks/tests/test_coder_guard*.py`, `test_hook_shell*.py`) and on the folders that hold them (`GUARD_DIRS`). Not covered, same class as the known gaps: a program started by an allowed command, a glob in the protected name. The role rule "never record `Approved:` or a gate verdict" is a role rule, not a hook: with `records/` open, nothing in the hook stops `pf-coder` from writing one, so the reviewer and the user must check records diffs. The hooks and tests of other agents (`tester_bash.py`, `tests_only.py`, their tests) are editable by `pf-coder`, which means it can loosen the limits of `pf-tester` and the read-only agents; the owner accepted this by choosing "all of `.claude/` except the guard".
   - **Superseded 2026-12-18 (`IMP-053`, pull request A):** the pass-through was fail-open for any non-empty agent type outside the read-only set. `readonly_bash.py` now passes only `OWN_HOOK_AGENTS` (`pf-coder`, `pf-tester`, which carry their own Bash hook); every other agent type, built-in (`general-purpose`, `Explore`) or unknown, gets the full check. New `test_agents_hook_drift.py` fails when an agent adapter with Bash has no known guard hook or when `READ_ONLY_AGENTS` plus `OWN_HOOK_AGENTS` differ from the Bash-capable agents. `.claude/settings.json` also denies the write-mode Neon MCP connectors (`mcp__claude_ai_Neon`, `mcp__plugin_neon_neon`; the connector connects as the database owner): `test_settings_guard.py` now accepts `Read(...)` and `mcp__...` deny rules and checks that the two Neon rules exist. Hook suite: 1000 passed. Live probes still pending after a session restart: that a Neon write tool is denied in the main session and in a built-in subagent, with another connector as a negative control; and that a built-in agent type is checked by the hook.
9. **`gh pr create` for `pf-coder`** (option B chosen by the owner: hook-restricted, user confirmation not verified).
   - **Done:** `coder_guard.py` allows exactly one `gh` form for `pf-coder`: the whole command line `[unset <proxy/CA vars> &&] gh pr create <flags>`, with a literal top-level `gh` (any case; no path forms, no wrappers such as `env`/`xargs`/`uv run`, no nesting in `bash -c`/`eval`/`find -exec`). Required flags: `--repo mrturo-pf/<name>`, `--head <branch>`, `--base main`, `--title`, `--body` (title and body on a single line, no `@`, no mention of protected paths); optional `--draft`; no other flag, no short flags, no positionals, no redirections. Everything else with `gh` stays blocked (`api`, `auth`, `secret`, `repo`, `issue`, `workflow`, `run`, `pr view|list|merge|close|edit|comment`, `alias`, `extension`, `--web`, `--body-file`, `--fill`, global flags). `readonly_bash.py` and `tester_bash.py` still reject `gh`; `pf-tester`, `pf-reader`, `pf-thinker`, and `pf-reviewer` have no `gh`.
   - **Case-insensitive command names:** `coder_guard.py` and `hook_shell.py` now match command names case-insensitively. Live probe: `GH --version` and `GIT --version` used to run the real binaries on macOS; now rejected.
   - **Confirmation (not verified):** the hook prints `permissionDecision: "ask"` for a valid `gh pr create` line so Claude Code can prompt. It prompted once (PR #100 was opened that way); two later identical runs executed with no recorded decline, and the owner does not remember whether a prompt appeared. The docs therefore say "restricted by the hook; the confirmation prompt is not verified", never "always prompts". The "explicit command" requirement is enforced by the orchestrator rule: the brief quotes the user's command and names the repository, head branch, and base `main`; briefs default to `--draft` unless the user says otherwise (the hook does not require it).
   - **Token:** the stored `gh` token (from `gh auth status`) has scopes `gist`, `project`, `read:org`, `repo`, `workflow`; `repo` is broad. Follow-up for the owner: consider a fine-grained token limited to `mrturo-pf` repositories (pull-request write, contents read).
   - **Residual and limits:** a program started by an allowed command (for example `python3 -c`) can still call `gh` or the API; the stored token is the real limit. PR text is public and can carry injected content; the hook cannot judge it. `gh run list|cancel|watch` stay blocked, so the root `AGENTS.md` pre-push check of active workflow runs stays a user action. `gh pr merge` stays with the user.
   - **Tests and probes:** hook suite 939 passed. Live probes rejected `gh --version`, `GH --version`, `gh auth status`, `gh pr view 1`, `xargs gh --version`, and `gh pr create` without `--body`; `pf-coder` opened PR #100 (draft) through the hook.
