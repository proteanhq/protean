---
table: cli
order: 120
---
**`protean check` reports a plain alias used as a field type**

`protean check` reports the warning `PLAIN_ALIAS_FIELD_TYPE` for each field whose type uses a [plain alias](../../reference/fitness-functions.md#plain-alias-field-type) such as `CustomerId = str`.
The alias must name simple types or collections of them, and a module in the domain's folder must assign it.
The run exits `1` at the default `[lint].level`, and `protean ir check` reports the IR as stale.

---fix---

Write the `type` statement the message names, such as `type CustomerId = str`, or suppress the finding.
When the message also gives a new declaration for the field, write both lines.
Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
