# Security review triggers

This is the single list that decides when `pf-security-reviewer` runs. The orchestrator
applies it mechanically to the file paths of `git -C <repo> diff --stat` (and untracked
files from `git status`) after each `pf-agt-coder` step; it is not a judgment call. Any match
runs the agent, at any change level. A change that matches nothing and is trivial under
[change-levels.md](change-levels.md) skips it.

| Group | A changed path or content matches when it is... |
| --- | --- |
| Identity and access | authentication, authorization, caller or principal handling, `X-PF-*` headers, gateway route maps and OpenAPI, `/user/internal/*`, workload principals (IMP-029) |
| Secrets and configuration | environment or settings loading, secret handling, `.env*` templates, CORS, debug flags, security headers, timeouts and deadlines |
| Data access | database roles and grants, connection setup, migrations, raw SQL, anything that builds a query |
| Dependencies and build | `requirements*`, `pyproject.toml`, `package.json` and lockfiles, `Dockerfile`, installer or setup scripts |
| Pipelines | `.github/workflows/**`, reusable workflows, deploy scripts under `scripts/` |
| Agent and tooling config | `.claude/**`, `.agents/**`, `.wibey/**`, hooks, permission settings, MCP configuration |
| Outbound and host access | HTTP clients and URL construction, subprocess or shell calls, file-path handling from input, file or temp-file creation |
| Observability | logging, error handlers, anything that writes request data, tokens, or financial payloads to an output |

When the orchestrator is unsure whether a path belongs to a group, it runs the agent: a
needless run costs less than a missed one. The agent may widen its own reading beyond the
diff to the callers and configuration that make a finding provable.
