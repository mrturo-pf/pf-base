# Local development helpers

`pf-services.sh` starts, stops, and restarts the local `pf-db`, `pf-svc-reference`, and
`pf-svc-income` stack. Runtime logs remain under the ignored `scripts/logs/` path.

## IMP-059 Code Puppy probes

`imp-059-code-puppy-probes.py` is an owner-run probe of what a Code Puppy JSON agent `tools` list enforces. `--local-only` runs the no-model roster check; without it, three throwaway-agent probes call a model in a temp directory outside the repository and judge the result by filesystem state.
