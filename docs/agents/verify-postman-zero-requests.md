# Verify: Postman runners fail when zero requests run

Proves that the `postman/` runners cannot exit successfully after executing nothing (`verification-discipline.md` item 9). Local and offline: dry-run only, no Newman, no network; no `gh`, `gcloud`, `psql` or deploy.

## Launch

Work from the repository root. Nothing is started:

```bash
cd postman
S=$(mktemp -d)
printf '{"info":{"name":"empty"},"item":[]}\n' > "$S/empty.json"
```

## Doctor

- `python3 --version` works; `scripts/run-postman-smoke.py` and `scripts/run-postman-payroll-contracts.py` exist.
- `pf-ecosystem.postman_collection.json` and `pf-ecosystem.postman_environment.local.json` exist (read only, never edited).
- `$S/empty.json` exists and `$S` was created by `mktemp -d`. The empty collection lives only there, never in a committed or CI path.

## Drive

Pass rule: the planted fixtures exit non-zero and the clean one exits 0 with a count above 0.

1. Planted, smoke: `python3 scripts/run-postman-smoke.py --collection "$S/empty.json" --environment pf-ecosystem.postman_environment.local.json --report "$S/r.xml" --dry-run; echo "exit=$?"`. Expected: `No read-only requests found` and a non-zero exit (guard at `request_count == 0`). Exit 0 is FAIL.
2. Clean, smoke: the same command with `--collection pf-ecosystem.postman_collection.json`. Expected: `Read-only requests selected: N` with N above 0 and `exit=0`. `--dry-run` writes the filtered collection to a temporary directory and never calls Newman.
3. Planted, payroll: `python3 scripts/run-postman-payroll-contracts.py --collection "$S/empty.json" --environment pf-ecosystem.postman_environment.local.json --pdf "$S/a.pdf" --xlsx "$S/a.xlsx" --report "$S/p.xml"; echo "exit=$?"`. Expected: `Collection is missing requests` and a non-zero exit, raised before Newman is looked up. Exit 0 is FAIL. The payroll script has no dry-run, so only this planted case is driven; do not run it on the real collection.

## Evidence

Keep only: the exit code of each of the three runs, the selected-request count N from step 2, and the verdict. Never paste output paths, environment contents, URLs or tokens.

## Cleanup

```bash
rm -rf "$S"
```

Remove only `$S`. The collection, environments, `test-results/` and the scripts are never modified.
