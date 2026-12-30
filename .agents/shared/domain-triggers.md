# Domain review triggers

This is the single list that decides when `pf-agt-finance-reviewer` runs. The orchestrator
applies it mechanically to the file paths of `git -C <repo> diff --stat` (and untracked
files from `git status`) after each `pf-agt-coder` step; it is not a judgment call. Any match
runs the agent, at any change level. A change that matches nothing and is trivial under
[change-levels.md](change-levels.md) skips it.

The agent compares a change with the financial rules registry. Its default location is
`modules/pf-svc-income/docs/financial-rules.md`. That file exists as an empty template (entries
with locations only; every value reads "TO BE FILLED BY THE OWNER"): the owner fills it
(improvement IMP-051, a reserved id not yet registered, is the proposed home for that work),
and until an entry is filled the agent reports every rule it touches as unverified, and a
rule absent from the registry cannot be verified. This file is the only place to change the path if the owner names
the registry differently.

| Group | A changed path matches when it is... |
| --- | --- |
| Contributions and tax calculation | files under `modules/pf-svc-income/src/payroll/domain/`, the calculation use cases and services under `src/payroll/application/` (for example `compute_income_tax.py`, `compute_unemployment_insurance.py`, `contribution_computation.py`, `complementary_insurance_cost_computation.py`), and `src/income/domain/` (including `quantizers.py` and `deflation.py`) |
| Rule constants | `modules/pf-svc-income/src/payroll/shared/constants.py` and any literal rate, cap, threshold, or tolerance moved or added in the calculation code |
| Rule data | seeds and migrations in `modules/pf-db` that define or change `INC_*` rate, plan, institution, or contribution-cap data (`db/*seed*.sql`, `alembic` versions that touch those tables) |
| Reference data | `modules/pf-svc-reference` routes, clients, and loaders for UF, UTM, exchange rates, economic indices, and income-tax brackets |
| Importers and reports | payslip importers, reconciliation, period review, and PDF or spreadsheet reports that compute or display a money or rate figure |
| The registry itself | the financial rules registry, and any document that states a rule's value, unit, validity, or source |

When the orchestrator is unsure whether a path belongs to a group, it runs the agent. The
agent may widen its reading beyond the diff to the callers, the seeds, and the tests that
make a finding provable.
