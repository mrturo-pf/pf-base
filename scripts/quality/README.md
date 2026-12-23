# Quality and documentation tools

- `check-language.py` — language-policy validation;
- `language-policy.txt` — allowed terminology and exclusions;
- `find-docs.sh` — documentation inventory;
- `search-words.sh` — read-only ecosystem search;
- `replace-words.py` — guarded word replacement;
- `search-words.jsonc.example` — local search configuration template;
- `detect-secrets.py` and `check-lockfiles.py` — security evidence scripts (IMP-064, below).

The ignored `scripts/search-words.json` remains at the scripts root so existing
local configuration and `.gitignore` rules remain stable.

## Security evidence scripts (IMP-064)

Read-only, stdlib-only (Python 3.11+). They scan git-tracked files only (never
ignored or untracked files, never git history), never write and never use the
network. Run them from the repository root, or pass `--root DIR`:

```bash
python3 scripts/quality/detect-secrets.py [--root DIR] [PATH ...]
python3 scripts/quality/check-lockfiles.py [--root DIR]
```

- `detect-secrets.py`: own patterns (`private-key`, `aws-access-key`, `github-token`,
  `google-api-key`, `generic-secret-assignment`). Explicit `PATH`s must be tracked files.
  Output: `{"tool", "findings": [{"path", "line", "rule", "value": "REDACTED"}],
  "skipped": [{"path", "reason"}], "incomplete", "limits": [...]}`; skipped reasons are `symlink`,
  `oversized` (over 1 MiB), `binary` and `unreadable`.
- `check-lockfiles.py`: rules `missing-lock`, `dependency-not-in-lock`, `install-script`
  and `lifecycle-script`. Output: `{"tool", "findings": [{"path", "rule", "detail"}],
  "skipped": [{"path", "reason"}], "incomplete", "limits": [...]}`; skipped reasons are
  `symlink`, `oversized` (over 5 MiB) and `unreadable`.

`incomplete` is `true` iff `skipped` is not empty: read it, because an incomplete scan
still exits `0` or `1` by findings. New limits: `detect-secrets.py` does not detect
unquoted, shorter than 12 characters, letter-or-digit-less or slash-containing secret
values; `check-lockfiles.py` does not check package-lock `lockfileVersion` 1
(`dependencies` key) or requirements files, and `missing-lock` fires when the lock is not
tracked in git (for example an ignored `uv.lock`).

Exit codes: `0` clean, `1` findings, `2` error (output is `{"tool", "error"}`).

Redaction: no output carries any part, length or hash of a value, and errors never
include file content. `limits` states that no findings is evidence, not proof of absence.

Tests (stdlib `unittest`, local run):

```bash
python3 -m unittest discover -s scripts/quality/tests
```
