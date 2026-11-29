# GitHub Secrets Without Active Repository References

Generated: 2026-11-29

This inventory lists secret names from `github-secrets-inventory.md` that do not have
active operational references in tracked repository files. Secret values are intentionally
excluded.

## No references found

These names were not found in tracked repository content:

- `PF_GATEWAY_API_KEY_LOCAL`
- `PF_SVC_GATEWAY_API_KEY_LOCAL`

## Historical-only references

These names were found only in historical improvement evidence or historical planning
text, not in active workflows/scripts/configuration:


## Explicitly active secrets

The following inventory names have active references and are therefore excluded from the
unused list:

- `API_KEY`
- `CLASP_CREDENTIALS`
- `DATABASE_URL`
- `ENDPOINT_API_KEY_1`
- `ENDPOINT_API_KEY_2`
- `GCP_PROJECT_ID`
- `GCP_SA_KEY`
- `GH_PAT`
- `MIGRATION_DATABASE_URL`
- `POSTMAN_API_KEY`
- `POSTMAN_COLLECTION_UID`
- `POSTMAN_ENV_UID_GCP`
- `POSTMAN_ENV_UID_LOCAL`
- `PF_GATEWAY_API_KEY_GCP`
- `PF_SHEETS_API_KEY`
- `SMTP_PASSWORD`

## Interpretation

A secret may still exist in GitHub even when no active repository reference remains. This
file is an inventory for review, not an instruction to delete secrets automatically.
Delete or rotate only after confirming repository history, external consumers, scheduled
jobs, and operational recovery procedures no longer depend on the name.
