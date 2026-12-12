# AGENTS.md — PF ecosystem

This file is the **ecosystem coordination guide** for the PF (Personal Finances)
workspace. It defines repository boundaries, ownership, cross-repository workflows,
shared safety rules, and integration contracts.

It does **not** define detailed implementation rules for individual repositories.
Before changing a subrepository, read that repository's own `AGENTS.md`. The local
`AGENTS.md` is authoritative for implementation, testing, and repository-specific
operations, provided it does not violate ecosystem-wide boundaries or safety rules.

## Purpose and document boundaries

This root file answers: **How is the ecosystem organized, and how do repositories
coordinate with one another?** It owns only rules that must be consistent across two
or more repositories.

A subrepository's `AGENTS.md` answers: **How do I implement, test, document, and
operate this repository correctly?** It owns the repository's architecture, language
and framework conventions, directory structure, local commands, test strategy,
deployment details, and repository-specific invariants.

Keep this boundary explicit:

- Add a rule to the **root** only when it describes ownership, cross-repository
  coordination, shared safety, or a contract consumed by multiple repositories.
- Add a rule to a **subrepository** when it describes implementation, testing,
  tooling, deployment, or operations specific to that repository.
- Do not copy a local technical rule into the root for convenience. Link to the local
  `AGENTS.md` instead.
- Do not put ecosystem-wide ownership or compatibility rules only in a local file.
  Document them here and link to the affected local instructions.
- When a rule appears to apply to both levels, keep the root rule short and generic;
  put the actionable details in the local repository's `AGENTS.md`.

Before editing any `AGENTS.md`, classify the change as **ecosystem coordination** or
**repository implementation guidance**. That classification determines the file to
change and prevents the root from becoming a duplicate implementation manual.

## Repository map

| Repository | Responsibility | Local instructions |
| --- | --- | --- |
| [`pf-db`](https://github.com/mrturo-pf/pf-db) | PostgreSQL schema, DDL, seeds, and Alembic migrations | [`modules/pf-db/AGENTS.md`](https://github.com/mrturo-pf/pf-db/blob/main/AGENTS.md) |
| [`pf-svc-reference`](https://github.com/mrturo-pf/pf-svc-reference) | Financial reference data and HTTP API | [`modules/pf-svc-reference/AGENTS.md`](https://github.com/mrturo-pf/pf-svc-reference/blob/main/AGENTS.md) |
| [`pf-svc-income`](https://github.com/mrturo-pf/pf-svc-income) | Payroll, tax, and employer domain plus HTTP API | [`modules/pf-svc-income/AGENTS.md`](https://github.com/mrturo-pf/pf-svc-income/blob/main/AGENTS.md) |
| [`pf-svc-gateway-proxy`](https://github.com/mrturo-pf/pf-svc-gateway-proxy) | Scale-to-zero routing facade for API Gateway to PF backends | [`modules/pf-svc-gateway-proxy/AGENTS.md`](https://github.com/mrturo-pf/pf-svc-gateway-proxy/blob/main/AGENTS.md) |
| [`pf-svc-user`](https://github.com/mrturo-pf/pf-svc-user) | PF-local user, workspace, membership, invitation, and identity-action service | [`modules/pf-svc-user/AGENTS.md`](https://github.com/mrturo-pf/pf-svc-user/blob/main/AGENTS.md) |
| [`pf-sheets`](https://github.com/mrturo-pf/pf-sheets) | Google Apps Script, Sheets integration, and Web App | [`modules/pf-sheets/AGENTS.md`](https://github.com/mrturo-pf/pf-sheets/blob/main/AGENTS.md) |
| `pf-svc-common` | Shared infrastructure and Make targets | [`modules/pf-svc-common/README.md`](https://github.com/mrturo-pf/pf-svc-common/blob/main/README.md) · [`modules/pf-svc-common/AGENTS.md`](https://github.com/mrturo-pf/pf-svc-common/blob/main/AGENTS.md) |

`gcp-scheduler-runner` (checked out at `../gcp-scheduler-runner`, outside this workspace) is
an **external dependency**, not a PF repository: it is shared with jobs outside PF and has no
local `AGENTS.md`. It runs the scheduled calls to the PF gateway. Minimal rules while it calls
PF: it authenticates to PF only as an approved workload principal (see `IMP-029`), mints its
token only for endpoints configured as PF workload endpoints, runs under a named runtime
service account, and does not retry `401` or `403`. Confirm its branch protection and required
checks before changing it, and never place PF credentials in its configuration.

The root repository (`pf-base`) contains ecosystem-level documentation, architecture
descriptions, and coordination rules. The Postman collection and environments are
owned by the independent [`pf-postman`](https://github.com/mrturo-pf/pf-postman)
repository. Each directory under `modules/` is an independent Git repository with
its own history, remote, and working tree. Run Git commands from the repository they
affect.

The generated `modules/INDEX.json` is the metadata catalog for
module checkouts. It is maintained by [`scripts/update-workspace.py`](scripts/update-workspace.py)
and is intentionally limited to real Git repositories directly under `modules/`;
repositories in `improvements/`, `postman/`, or other locations are not included.
Symlinked aliases are excluded so one checkout cannot appear twice.

Each index entry has this structure:

```json
{
  "name": "repository directory name",
  "path": "modules/repository-name",
  "technologies": [],
  "languages": [],
  "ci": [],
  "documentation": [],
  "buildSystems": [],
  "currentBranch": "branch or null",
  "workingTreeClean": true,
  "lastCommit": {"hash": "...", "date": "...", "subject": "..."},
  "tracking": {"branch": "origin/main", "ahead": 0, "behind": 0},
  "url": "https://github.com/example/repository.git"
}
```

The technology, language, CI, documentation, and build fields are inferred from
local files. Git fields describe the local checkout and may be absent when Git
cannot provide the corresponding value. Remote URLs are sanitized before writing;
embedded credentials are never stored. Regenerate the index after changing module
checkouts with:

```bash
python3 scripts/update-workspace.py
```

## Ownership boundaries

| Responsibility | Owner | Consumers |
| --- | --- | --- |
| PostgreSQL schema, DDL, migrations, and schema seeds | `pf-db` | `pf-svc-reference`, `pf-svc-income` |
| Financial reference-data domain and service behavior | `pf-svc-reference` | `pf-svc-income`, `pf-sheets` |
| Payroll and tax domain and service behavior | `pf-svc-income` | ecosystem clients |
| User identity, workspace, membership, invitation, and identity-action behavior | `pf-svc-user` | `pf-svc-gateway-proxy`, ecosystem clients |
| Spreadsheet synchronization and Apps Script Web App | `pf-sheets` | Google Sheets and service clients |
| Shared development/build infrastructure | `pf-svc-common` | ecosystem repositories |

Schema ownership and domain ownership are different responsibilities. `pf-db` owns
how shared database objects are defined and migrated. A service owns the business
data and behavior for its domain, including which service writes its tables.
Services may read shared data according to the owning repository's documented schema
and integration contracts. Only the service that owns a domain should write its domain
tables; do not change another repository's implementation as a local workaround.

## Dedicated database identities

Every service that connects directly to a shared database must use its own
service-dedicated database user or role. The identity must have only the
least-privilege permissions required by that service's approved domain and
integration contract; shared runtime users, database-owner users, and
owner-level credentials are prohibited for service traffic. Migration, backup,
and operator identities must remain separate from runtime identities. The
schema-owning repository defines the role/grant matrix, and consuming services
must not bypass it with a broader credential.

## Cross-repository change protocol

Before changing code, identify every repository affected and read each affected
repository's local `AGENTS.md`.

### Database and schema changes

1. Define the required schema behavior and compatibility checks.
2. Implement the DDL and migration in `pf-db`, which is the schema owner.
3. Coordinate matching ORM/model and repository changes in consuming services.
4. Apply and validate the migration before deploying consumers that require it.
5. Update relevant database documentation and integration fixtures.

Services must not edit ORM models for a schema change without a corresponding,
reviewed migration in `pf-db`.

### HTTP and integration contract changes

1. Update the repository that owns the contract.
2. Update that repository's `docs/api.md` in the same change.
3. Update the shared Postman collection and environments when applicable.
4. Update all known consumers and validate the complete workflow.

The ecosystem's HTTP surface includes FastAPI endpoints from `pf-svc-reference`,
`pf-svc-income`, and `pf-svc-user`, and Google Apps Script Web App endpoints from `pf-sheets`.
These are
HTTP contracts, but they do not share the same runtime, framework, or deployment
model.

### Deployment and infrastructure changes

Check dependency order and rollback behavior across repositories. Database migrations
must be applied before a service receives traffic. Prefer the cheapest viable cloud
architecture: scale-to-zero, on-demand jobs, free tooling, and no unnecessary
provisioning. Any infrastructure proposal must state its cost impact and the cheaper
alternatives considered.

## Agent delegation

Project subagents live in `.claude/agents/`. Delegate to them instead of working
inline when the request matches:

| Agent | Use when the request is to... | Access |
| --- | --- | --- |
| `pf-reader` | locate code, trace behavior across repositories, summarize architecture, or explain how something works | read-only |
| `pf-thinker` | design a solution, compare approaches, plan an implementation, define a cross-repository contract, assess risks and trade-offs, or answer the design questions `pf-product-owner` and `pf-tech-lead` raise | read-only |
| `pf-coder` | write or modify code, the unit tests that accompany it, or documentation in a specific repository, including `postman/` and the `pf-improvements` documentation outside `records/`; never git history, remotes, cloud, applying migrations, or `.claude/` (hook-enforced) | read/write |
| `pf-tester` | write and run behavior, contract, or acceptance tests in a specific repository, or reproduce a failure with a test; edits test files only and runs only read-only or documented test commands (hook-enforced) | read/write (tests only) |
| `pf-product-owner` | define every new improvement at intake with `pf-tech-lead`, approve or reject a Level M or L improvement at its product gates, and give a light product check to lower-level work; judges value, scope, priority, cost, and acceptance; never design, technical soundness, code, or the approval itself | read-only, no shell |
| `pf-tech-lead` | define every new improvement at intake with `pf-product-owner`, approve or reject a Level M or L improvement at its technical gates, and give a light technical check to lower-level work; judges architecture, ownership, security, data, reliability, validation, rollout, and maintainability; never product value, code, or the approval itself | read-only |
| `pf-reviewer` | independently review a change against ecosystem rules before it is considered done, given the goal, the affected repositories, and the files the brief allows | read-only |

Enforcement and setup:

- Hooks live in `.claude/hooks/` and are declared in each agent's frontmatter:

  | Hook | Agent (matcher) | Enforces |
  | --- | --- | --- |
  | `readonly_bash.py` | `pf-reader`, `pf-thinker`, `pf-reviewer`, `pf-tech-lead` (`Bash`) | read-only shell commands only (`git -C` only for paths inside the workspace) |
  | `tests_only.py` | `pf-tester` (`Edit\|Write`) | edits only inside the test directories and a module-root `conftest.py`, after resolving symlinks; the one exception outside the workspace is `.py` files under the sibling `../gcp-scheduler-runner/test/` |
  | `tester_bash.py` | `pf-tester` (`Bash`) | read-only commands plus the test and lint commands documented in the repositories (and the sibling runner's own tests, below `../gcp-scheduler-runner/test/`) |
  | `coder_guard.py` | `pf-coder` (`Bash\|Edit\|Write`) | no git history or remote changes, cloud or database CLIs, migrations, or publishing; no `.claude/` or `improvements/records/`; no path outside the workspace; no reads of credential files; no writes to `tests/contract/` or `tests/acceptance/` |
  | `.claude/settings.json` | every agent and the main session (`Read`, and best-effort `Grep` and `Glob`) | `permissions.deny` rules for credential files (`.env*`, `secrets/`, keys, `~/.ssh`, `~/.aws`, ...); kept in step with `readonly_bash.py` by `test_settings_guard.py` |

  `pf-product-owner` has no shell. `hook_shell.py` is a helper shared by `tester_bash.py` and
  `coder_guard.py`, not a hook. Hooks and deny rules are a guard against accidents, not a
  sandbox (the credential rules are best-effort for `Grep`, `Glob`, and Bash): a test that
  runs is arbitrary code, and no pre-run hook can stop it. The proposed post-run check is
  in [`docs/agents/scope-check-proposal.md`](docs/agents/scope-check-proposal.md).
- Project-agent hooks run only after the user accepts the folder trust prompt. Because
  an inactive hook fails silently, every read-only agent that has a shell starts with a
  sandbox probe (`touch /tmp/pf-sandbox-probe` must be rejected) and stops with
  `SANDBOX INACTIVE` when it is not.
- Run the hook tests with `python3 -m pytest -q .claude/hooks/tests`; when `pytest` is not
  installed, use `uv run --no-project --with pytest python -m pytest -q .claude/hooks/tests`.
  Change a hook and its tests together.
- Outside the workspace root, `pf-tester` may only edit and run the tests below `../gcp-scheduler-runner/test/` (an owner-approved exception); no other agent writes outside it.
- Subagents cannot call other agents. When one needs exploration or a design, it returns
  a request and the main session runs the other agent and re-invokes it (see
  [Reviewer protocol](#reviewer-protocol)).
- Start Claude Code from the workspace root (`pf/`). Project agents and their hook paths
  resolve from there; a session opened inside `modules/<repo>` does not see them.
- `docs/agents/verification-discipline.md` is the shared list of failures that have
  already happened here; `pf-tech-lead` applies it at every gate and `pf-reviewer` checks
  the ones a diff can show. It lives outside `.claude/agents/` because Claude Code treats
  every Markdown file in that folder as an agent.

### Change levels

This is the single definition of the levels; agent definitions refer to it and do not
restate it.

| Level | Definition |
| --- | --- |
| S | One repository, no Level L trigger, no design needed, and no change to a money or rate calculation |
| M | One repository, no Level L trigger, and a design is needed before implementation; a change to a money or rate calculation is at least Level M, even when it fixes a documented defect |
| L | Any of: a database schema change; a change to a public HTTP or integration contract; a security control (authentication, authorization, a trust boundary, secret handling); a destructive or irreversible operation; a user-visible behavior change, other than fixing a defect against behavior the repository already documents (the brief cites it as `path:line`); more than one repository |

A change that triggers any Level L item is Level L regardless of its size. A reviewer who
finds that a lower-level change triggers one says so, and the user re-levels it.

A Level S change is **trivial**, and may skip `pf-reviewer`, only when it consists
exclusively of the categories that need no artificial tests in the last bullet of
[Shared rules](#shared-rules): documentation-only, formatting-only, mechanical refactors,
and generated files.

### Standard flow by change type

Every improvement registered in `pf-improvements` starts with an intake review. After
that, its change level (S, M, L) decides the sequence. The `pf-product-owner` and
`pf-tech-lead` verdicts gate improvements at Level M and L. For Level S and routine work
both give a light check: on a plan, `pf-product-owner` first and then `pf-tech-lead`; on
a finished change, `pf-tech-lead` first and then `pf-product-owner`.

| Situation | Sequence |
| --- | --- |
| Question or exploration | `pf-reader` |
| New improvement registered in `pf-improvements` (any level), before its Issue and artifacts | `pf-product-owner` then `pf-tech-lead` design it together (intake review), with `pf-thinker` and `pf-reader` when they need depth or exploration; they propose its Queue rank and roadmap position; user approves and records |
| Level S (see [Change levels](#change-levels)) | `pf-coder`, then `pf-reviewer` unless the change is trivial, then `pf-tech-lead` and `pf-product-owner` (light checks) |
| Level M | After its intake review: `pf-thinker` (recommendation), `pf-product-owner` (recommendation gate), `pf-tech-lead` (technical recommendation gate), user approval, `pf-tester` (contract or acceptance tests first), `pf-coder`, `pf-reviewer`, `pf-tech-lead` (technical acceptance gate), `pf-product-owner` (acceptance gate), user closes |
| Level L | After its intake review, as Level M, with `pf-reader` first when there is uncertainty, and one `pf-coder` per repository in dependency order (schema before consumers); when an HTTP contract changes, one more `pf-coder` for `postman/` after the repository that owns the contract |
| Routine work outside an improvement | `pf-coder`, `pf-reviewer`, `pf-tech-lead` and `pf-product-owner` (light checks); add `pf-thinker` only when the change crosses repositories or contracts, and then `pf-product-owner` and `pf-tech-lead` check its plan before `pf-coder` starts |

### Handoffs

| Agent | Receives | Returns | Recorded in |
| --- | --- | --- | --- |
| `pf-reader` | a question and the repositories to look in, or a **Request for pf-reader** from `pf-thinker`, `pf-product-owner`, or `pf-tech-lead` | conclusion first, then `path:line` evidence | the session only |
| `pf-thinker` | the goal, constraints, and brief, or a **Question for pf-thinker** from a reviewer | recommendation, ordered steps per repository (each one `pf-coder` run), risks, open questions | the improvement's recommendation and plan, drafted for the user |
| `pf-product-owner` | the improvement artifacts (brief, recommendation, plan, evidence), never the conversation; at intake, the idea, its evidence, and the current index, roadmap, and Queue rank | verdict, then value, scope, priority, cost, acceptance, conditions; at intake, the **Intake proposal** | `Product-review:` in the recommendation metadata; the acceptance verdict in the plan's change log; the intake proposal in the session until the user approves it |
| `pf-tech-lead` | the improvement artifacts (brief, recommendation, plan, evidence) and the `pf-reviewer` summaries, never the conversation; evidence about deployed state must be in the artifacts; at intake, the product owner's **Intake proposal** | verdict, then architecture, security, data, reliability, validation, rollout and rollback, debt, conditions; at intake, its part of the **Intake proposal** (level, dependencies, order, rank and position) | `Tech-review:` in the recommendation metadata; the acceptance verdict in the plan's change log |
| `pf-tester` | the behavior or contract to prove and the target repository | tests added, validation output, failures found | the repository's test files; failures reported to the user and `pf-coder` |
| `pf-coder` | one repository's steps, allowed files, and definition of done | changed files per repository with `git diff --stat`, validation output, unrequested decisions | the working tree; for improvements, the main session writes the plan's change log from this report (`pf-coder` never edits `improvements/records/`) |
| `pf-reviewer` | the goal, the declared level, the affected repositories, and the list of files the brief allows, never the implementer's reasoning | `READY` or `CHANGES NEEDED` with findings by severity | the session; a summary in the plan's validation record for improvements |

### Reviewer protocol

`pf-thinker`, `pf-product-owner`, and `pf-tech-lead` cannot call other agents. When they
need exploration or a design they return one of these blocks, and the main session runs
the other agent and re-invokes them with the answer. They may send both in one reply;
ask for everything needed at once to save rounds.

- **Request for pf-reader.** The question; the repositories to look in; the evidence
  needed (`path:line`). The main session runs `pf-reader` (in parallel for independent
  questions) and passes the findings back. Without them, the requester delivers only a
  provisional result and marks what depends on them.
- **Question for pf-thinker.** The one question; the context it needs (artifact paths,
  `path:line`); the options already seen; what answer would let the requester decide.
  `pf-product-owner` and `pf-tech-lead` return it together with a `NEEDS INFORMATION`
  verdict. `pf-thinker` answers that question only, with the options, one recommendation,
  and what it could not verify; it does not widen the scope and it does not decide. The
  requester judges the answer as any other design. After two rounds without resolution,
  the point goes to the user.

Reading rule for all three: read directly only the artifacts under review, `AGENTS.md`
files, and specific `path:line` ranges. `pf-reader` is a light model, so treat its
findings as leads and confirm yourself the lines that decide a verdict or block a gate.

### Parallelism

- Run several `pf-reader` agents in parallel for independent questions.
- Run `pf-coder` agents in parallel only for repositories that do not depend on each
  other. Anything that depends on a schema change waits for the `pf-db` step.
- Never run two agents on the same repository at the same time.
- Run `pf-product-owner` and `pf-tech-lead` only at intake, at their gates, and for light
  checks; they are the most expensive agents. At intake and at the recommendation gate
  run `pf-product-owner` first (is the work worth doing?) and `pf-tech-lead` second (is it
  sound?); at the acceptance gate run `pf-tech-lead` first (is it technically proven?) and
  `pf-product-owner` second (does it meet the brief?). Never run them in parallel on the
  same step.

### Contract and acceptance tests

Behavior, contract, and acceptance tests that `pf-tester` writes before implementation
live in `tests/contract/` (an observable contract: an HTTP interface, a schema, a
function boundary) and `tests/acceptance/` (an acceptance criterion from the brief) of
the module repository that owns the behavior; unit tests stay where each repository
already keeps them. A module creates these folders when its first improvement needs them
and documents them in its own `AGENTS.md` at that point; nothing is created empty.
`pf-coder` may read and run these tests but cannot write to
`modules/*/tests/contract/` or `modules/*/tests/acceptance/` (the `coder_guard.py` hook
blocks the main write paths; see [`docs/agents/hardening-status.md`](docs/agents/hardening-status.md)
item 1), so a test is not changed to pass: when the code and a contract test disagree,
`pf-coder` stops and reports. Only `pf-tester` changes such a test on purpose, and only
with the owner's explicit approval recorded in the brief and a `pf-reviewer` check of
that diff, which is the control for a deliberate change. The hook is a best-effort guard
against accidents, not a sandbox: it does not stop an ancestor directory being removed, a
glob in the protected name, or a program started by an allowed command.

### Stop and escalate

- An agent that needs another repository or a file outside its brief stops and reports;
  it does not work around the boundary.
- `pf-reviewer` findings of high severity return to `pf-coder`; after two rounds, ask
  the user.
- A failure `pf-tester` attributes to the code returns to `pf-coder`; the test is not
  changed to pass.
- A reviewer's `NEEDS INFORMATION` goes to the user when the missing piece is a fact or
  decision only the owner has. When it carries a **Question for pf-thinker** (a design
  doubt), follow the [Reviewer protocol](#reviewer-protocol).
- For `pf-product-owner` and `pf-tech-lead` alike, `NOT APPROVED` stops the flow until the
  user decides, and `APPROVED WITH CONDITIONS` requires each condition to be resolved, or
  explicitly overridden by the user, before implementation. The tech lead marks its
  conditions as blocking or follow-up; only blocking ones gate the next step.
- When `pf-product-owner` and `pf-tech-lead` disagree, the user decides. Neither can
  override the other: the product owner owns value, scope, and priority; the tech lead
  owns technical soundness and safety.
- The `pf-product-owner` and `pf-tech-lead` verdicts are required inputs, not the approval:
  only the user records approval.

### Rules

- Every new improvement gets an intake review: `pf-product-owner` first, then
  `pf-tech-lead`, passing each output to the other through the main session (at most two
  rounds, never in parallel), with `pf-thinker` and `pf-reader` when they ask. They always
  propose the item's Queue rank and roadmap position; the user approves and records both,
  and the roadmap and the Project are updated together.
- Prefer `pf-reader` for broad exploration so the main context stays small; the
  [Reviewer protocol](#reviewer-protocol) defines how the agents that cannot call it ask.
- Every `pf-thinker` plan is read against the `pf-product-owner` and `pf-tech-lead` criteria
  (self-check in its output) before it goes to them; the self-check is not an approval.
- Review the `pf-thinker` plan with the user when it affects contracts or ownership
  before handing steps to `pf-coder`.
- Every delegation brief states: the goal in one sentence, essential context, the
  repository or files allowed (and forbidden), what to return and in what format, and
  the definition of done. Subagents do not see the conversation.
- Delegation does not relax any shared rule: agents must not commit, push, create
  branches, open pull requests, or create issues without an explicit user command.
- When changing an agent definition, keep its `description` aligned with this table.

Repository-specific delegation rules, if any, belong in that repository's local
`AGENTS.md`.

## Repository contribution workflow

Every PF repository, including `pf-base`, `pf-postman`, and `pf-improvements`,
uses the same delivery workflow: work on a dedicated branch and submit every change
through a pull request targeting `main`. `main` is protected in every repository:
direct pushes, force-pushes, and deletion are blocked, and the repository's required
status checks must pass before merge. Merges to `main` are the release input for each
repository's CI and release automation. `workflow_dispatch` remains available for
intentional manual reruns and operational actions.

Every repository also requires the shared `Documentation links` check (strict
`pf-svc-common/scripts/check_docs.py`: broken links, missing anchors, and
maintainer-local paths). Other required checks, review rules, and release automation
are repository-specific and
are documented in each local `AGENTS.md`. The repositories remain public, with
GitHub Issues, Projects, forks, and pull requests enabled where supported by each
repository's settings.

## Shared rules

- Do not autonomously commit, push, create branches, open pull requests, or create
  issues. These actions require an explicit user command.
- Use SemVer and Conventional Commits in English.
- Keep code, identifiers, comments, and documentation in English, except official
  Chilean regulatory terms, source literals, and seed data when translation would
  change their meaning.
- Do not add or expand product-facing CLI commands without explicit user approval.
  Existing development, deployment, and automation tools such as `make`, `clasp`, and
  repository scripts may be used.
- Never commit secrets, credentials, or sensitive personal/health data.
- Do not introduce silent fallbacks or bypass an owning repository's boundary.
- Preserve the financial-precision contract: Python monetary/rate values use
  `Decimal`, and PostgreSQL monetary/rate columns use `NUMERIC`.
- Behavioral changes must follow the applicable test policy in the local repository.
  Cross-repository changes should begin with an observable contract or acceptance test
  and must validate compatibility at the integration boundary.
- Every HTTP request handled by a `pf-svc-*` backend must have an effective
  `X-Request-ID`: preserve a valid canonical UUIDv4 supplied by the caller, generate
  one when absent, normalize valid uppercase input, reject malformed/oversized/duplicate
  values with `400`, echo the effective ID in the response, bind it as `request_id` in
  structured logs, and propagate it unchanged across backend calls and retries. Do not
  create a parallel correlation header. New backend services and clients must adopt
  this contract before release.
- The GCP API Gateway is the only approved production entry point for `pf-svc-*`
  traffic. External callers and backend-to-backend calls must use the gateway facade;
  direct Cloud Run URLs are restricted to the gateway/proxy path, controlled rollback,
  and explicitly authorized operator diagnostics. Do not publish direct Cloud Run URLs
  as consumer endpoints in documentation, configuration, or integration code. The
  current direct income-to-reference call (Cloud Run URL with a Google identity
  token) is transitional only and must not be treated as the final architecture.
- Documentation-only, formatting-only, mechanical refactors, and generated files do
  not require artificial tests, but applicable validation still has to run.

## Documentation contracts

These files describe public or cross-repository behavior and must stay synchronized
with implementation:

- `modules/pf-svc-reference/docs/api.md`
- `modules/pf-svc-income/docs/api.md`
- `modules/pf-sheets/docs/api.md`
- `modules/pf-svc-user/docs/api.md`

The backend request correlation contract is a cross-repository behavior rather than a
file: `X-Request-ID`, canonical UUIDv4 validation, `request_id` structured logging,
response echoing, and downstream propagation must stay consistent across every
`pf-svc-*` backend and the gateway proxy.

The canonical Postman collection and environments live in the independent
[`pf-postman`](https://github.com/mrturo-pf/pf-postman) repository. Update that
repository for Postman contract catalog changes; do not recreate Postman assets in
`pf-base`.

If an endpoint path, request/response shape, authentication rule, or error contract
changes, update the owning repository's API documentation and the relevant Postman
assets in the same change. When documentation and implementation disagree, verify the
actual route definitions, `GET /openapi.json`, or `pf-sheets/src/interfaces/webapp.js`
before deciding which one is stale.

## GitHub and network operations

Some networks set HTTP(S) proxy environment variables that break `gh` connectivity
or TLS. Before any interaction with GitHub through `gh`, including read-only
commands, clear them in the same shell:

```bash
unset HTTP_PROXY HTTPS_PROXY ALL_PROXY NO_PROXY http_proxy https_proxy all_proxy no_proxy
```

If `gh` reports `tls: failed to verify certificate: x509: certificate signed by
unknown authority`, first run [`scripts/github/gh-healthcheck.sh`](scripts/github/gh-healthcheck.sh)
(or ask the user to run it in another terminal). The script clears
`SSL_CERT_FILE`/`_SSL_CERT_FILE`, resets proxies, prints the relevant environment,
and verifies `gh` access. Do not bypass TLS verification with insecure flags or
assume GitHub state when this check fails.

Before pushing, inspect the target repository's active workflow runs and cancel only
older active runs for the same workflow, branch, and repository. Active means a
`queued`, `pending`, `in_progress`, or `waiting` status field; never cancel completed
runs or runs from another branch or workflow. Verify each cancellation before pushing,
then monitor the new run by its exact SHA or run ID (for example with `gh run watch`).
Manual deployment approval always requires explicit user authorization.

If GitHub is unreachable, retry a couple of times with a short wait and stop; never
loop indefinitely, and never assume a push, cancellation, or approval check succeeded
because an earlier command in the same sequence did. Report the blocker to the user
and wait for connectivity to be fixed or for an explicit retry.

## Local checkout layout

The workspace uses these local directories for independent repositories that are
not under `modules/`:

- `postman/` → `mrturo-pf/pf-postman`
- `improvements/` → `mrturo-pf/pf-improvements`

Use those existing checkouts for work on the corresponding repositories. Do not
clone either repository again under `modules/` or another sibling directory.


Use this sequence:

1. Identify the repository or repositories affected.
2. Read the relevant local `AGENTS.md` files.
3. Inspect the existing implementation, tests, and documentation.
4. For cross-repository work, define the contract and ownership before editing.
5. Make the smallest cohesive change in each affected repository.
6. Run each repository's documented validation commands.
7. Review each repository's diff and status independently.
8. Commit only when explicitly requested; never push unless explicitly requested.

For detailed architecture, development, testing, database, and deployment rules, use
the local documentation referenced by the relevant subrepository's `AGENTS.md`.
