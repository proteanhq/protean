---
table: cli
order: 90
---
**`protean check` reads imports inside a method**

`protean check` resolves names imported inside a method, so a domain that imports inside methods can get new or fewer findings.
`protean ir check` reports a materialized IR as stale.

---fix---

Run `protean check` and fix or suppress each new finding.
Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
