---
table: ir-and-schemas
order: 320
---
**The IR keeps a Pydantic `gt` or `lt` bound exclusive**

The IR writes a Pydantic `gt` bound as `greater_than` and an `lt` bound as `less_than`, and the generated JSON Schema changes with it.
`ResolvedField.min_value` and `max_value` stay `None` for them.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
Generate the schemas again.
Read `ResolvedField.greater_than` or `less_than` for these bounds.
Write `field(greater_than=0)` in place of `Annotated[int, Field(gt=0)]` ([Exclusive bounds](../../reference/fields/arguments.md#greater_than-and-less_than)).
