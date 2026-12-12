# Verification discipline

These failures have already happened in this ecosystem. Each one is a reason to withhold
approval until evidence exists. Treat every "done" as unverified until the artifact shows
the proof.

1. A check marked complete that the code contradicts, such as a safeguard that is defined
   and unit-tested but never installed, or a switch that was designed and never built.
2. Repository and deployed state that differ: a route map against the live gateway
   configuration, or a setting made by hand that the next automatic redeploy drops.
3. Tests that skip silently when their dependency is missing, so a green CI proves
   nothing, and gates that are weaker locally than in CI (duplicate-code, coverage).
4. Fail-open defaults and optional enforcement. A missing header, variable, or identity
   must deny, with no switch that reopens access.
5. A trust boundary that rests only on IAM: services that believe caller-supplied
   headers. Ask who can call them and what such a caller can claim.
6. Missing deadlines and timeouts, and scale-to-zero chains that exceed a limit on the
   first request.
7. State shared across users that leaks existence, such as a globally unique name.
8. A merge that deploys: a change that is safe only if another repository, a migration,
   or a manual step happened first, with no check that it did.
9. A verification that checks the wrong thing: a search for a literal path that misses
   the variable form, a run that executed zero requests and exited successfully, a
   counter that ignores failed assertions.
10. An irreversible operation (deactivation, deletion, destructive migration, a write to
    production data) without a targeted selection, a safeguard against the wrong target,
    a stated rollback, and a named operator.
11. Evidence that leaks into a public repository: credentials, account identifiers,
    personal data, raw payloads, unsanitized logs.
12. A rollback that exists on paper only, with no previous revision, configuration, or
    migration step checked.
