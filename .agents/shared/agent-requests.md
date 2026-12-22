# Reviewer protocol

`pf-agt-planner`, `pf-agt-product-owner`, `pf-agt-tech-lead`, `pf-agt-sec-reviewer`, `pf-agt-finance-reviewer`, and `pf-agt-architect`
cannot call other agents. When they
need exploration or a design they return one of these blocks, and the main session runs
the other agent and re-invokes them with the answer. They may send both in one reply;
ask for everything needed at once to save rounds.

- **Request for pf-agt-code-explorer.** The question; the repositories to look in; the evidence
  needed (`path:line`). The main session runs `pf-agt-code-explorer` (in parallel for independent
  questions) and passes the findings back. Without them, the requester delivers only a
  provisional result and marks what depends on them.
- **Question for pf-agt-planner.** The one question; the context it needs (artifact paths,
  `path:line`); the options already seen; what answer would let the requester decide.
  `pf-agt-product-owner`, `pf-agt-tech-lead`, `pf-agt-sec-reviewer`, `pf-agt-finance-reviewer`, and `pf-agt-architect` return it
  together with a `NEEDS INFORMATION` verdict. `pf-agt-planner` answers that question only, with the options, one recommendation,
  and what it could not verify; it does not widen the scope and it does not decide. The
  requester judges the answer as any other design. After two rounds without resolution,
  the point goes to the user.

Reading rule for all of them: read directly only the artifacts under review, `AGENTS.md`
files, and specific `path:line` ranges. `pf-agt-code-explorer` is a light model, so treat its
findings as leads and confirm yourself the lines that decide a verdict or block a gate.
