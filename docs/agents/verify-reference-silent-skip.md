# Verify: pf-svc-reference tests cannot skip silently

Proves that a green `make test` / `make check` in `modules/pf-svc-reference` ran the integration tests, not skipped them (`verification-discipline.md` items 3 and 9). Local, offline, read-only; no `gh`, `gcloud`, `psql`, network or deploy.

## Launch

Work from the repository root. Nothing is installed or started by this runbook:

```bash
cd modules/pf-svc-reference
S=$(mktemp -d)
```

## Doctor

- `.venv/bin/pytest` exists (run `make install` first if not) and the Docker daemon answers (`docker info`). The images `postgres:16-alpine` and `testcontainers/ryuk` must already be local (`docker image ls`): the runbook never pulls. Docker is a stated precondition: without it every integration test skips, and without the images they error, so report `NOT VERIFIED`, never pass, and stop.
- The pf-db checkout exists at `PF_DB_PATH` (default `../pf-db`, file `db/01_schema.sql`). If missing, report `NOT VERIFIED`.
- `$S` is an empty directory created by `mktemp -d`.

## Drive

`tests/conftest.py` skips (`pytest.skip`) every integration test when Docker or the pf-db SQL fixtures are missing and has no `CI` guard, unlike `pf-svc-income`. The runbook therefore counts skips itself. Pass rule: zero skipped, zero errors and at least one passed; errors mean the dependency is missing, so `NOT VERIFIED`.

1. Planted failing fixture: `PF_DB_PATH="$S" PATH=".venv/bin:$PATH" pytest -q -rs 2>&1 | tail -3`. `$S` is empty, so the schema file is missing. Expected: `skipped` greater than 0, which the pass rule treats as FAIL. If it reports 0 skipped, the check is vacuous: report FAIL.
2. Clean tree: `PATH=".venv/bin:$PATH" pytest -q -rs 2>&1 | tail -3`. Expected: `passed` greater than 0 and no `skipped`. Any skip is FAIL; any error is `NOT VERIFIED`; read the `-rs` reason lines.
3. The same rule applies to `make test` output, which runs the same `pytest`.

## Evidence

Keep only counts: for each of the two runs, the number passed, skipped and failed, and the verdict (`PASS`, `FAIL` or `NOT VERIFIED`). Never paste test output, paths, URLs, environment values or the contents of `.env`.

## Cleanup

```bash
rm -rf "$S"
```

Remove only `$S`. Do not touch `.venv`, `.env`, the pf-db checkout or any Docker container or image; `testcontainers` removes its own containers.
