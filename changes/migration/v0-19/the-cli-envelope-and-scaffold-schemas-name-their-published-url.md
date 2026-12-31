---
table: ir-and-schemas
order: 80
---
**The CLI envelope and scaffold schemas name their published URL**

The CLI result envelope schema's `$id` is `https://docs.proteanhq.com/assets/cli/v0.1.0/envelope.schema.json`, and the scaffold ChangePlan schema's is `https://docs.proteanhq.com/assets/scaffold/v0.1.0/schema.json`.
`--json` output does not change.

---fix---

Use the new URL where a tool loads either schema by its `$id` or keeps it in a schema registry under that `$id`.
