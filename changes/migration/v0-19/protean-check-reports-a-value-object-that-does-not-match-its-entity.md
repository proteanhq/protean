---
table: cli
order: 130
---
**`protean check` reports a value object that does not match its entity**

`protean check` reports the warning `VALUE_OBJECT_ENTITY_MISMATCH` for each entity field that a value object passed to `from_value_object()` lacks or declares with a different type or limit.
It skips the link to the parent and each `auto()`, `timestamp()` and `@computed` field of the entity.
It also skips a `Date` or `DateTime` field with `auto_now` or `auto_now_add`.
The run exits `1` at the default `[lint].level`, and `protean ir check` reports the IR as stale.

---fix---

Declare the field on the value object with the entity's type and limits, or suppress the finding.
See [Fitness functions](../../reference/fitness-functions.md#value-object-entity-mismatch).
Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
