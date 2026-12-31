---
table: cli
order: 150
---
**`HANDLER_PERSISTS_AND_CALLS_OUT` follows each run of a method**

`protean check` follows the runs of a method, where it compared source positions before.
It reports a loop that calls out, persists and can start another iteration, and an external call that runs after a `repository_for(...)` call in the same expression.
It no longer reports a persist and an external call on separate runs.
When a domain's findings change, `protean ir check` reports the IR as stale.

---fix---

Split each newly reported method, or suppress the finding.
See [the runs that the rule follows](../../reference/fitness-functions.md#handler-persists-and-calls-out).
Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
