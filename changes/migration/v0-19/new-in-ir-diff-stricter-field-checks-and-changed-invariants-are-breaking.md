---
table: ir-and-schemas
order: 110
---
**New in `ir diff`: stricter field checks and changed invariants are breaking**

`ir diff` reports a breaking `field_check_tightened` or `field_validator_changed` on an aggregate, an entity, a value object or an event.
It reports a breaking `invariant_added` or `invariant_changed` on an aggregate, an entity or a value object, and a `contract_field_check_tightened` for a published event. 0.18 did not rate these changes.
Against an older baseline, an option that the baseline does not record counts as added.
The exception is the `max_length` of 36 on an identifier that holds generated UUID text and that the baseline records with the type `Auto`, such as the `id` that Protean adds.
An unchanged `Identifier(identifier=True)` field that holds such text still reports the added `max_length`.
Under `strictness = "strict"`, it exits 1 and the `protean-check-compat` hook fails.

---fix---

Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
Correct the stored data that breaks a new rule before you deploy it.
For an event, bump `__version__` and register an upcaster.
See [Field checks, validators and invariants](../../reference/compatibility/index.md#field-checks-validators-and-invariants) and [Comparing with an older IR](../../reference/compatibility/index.md#comparing-with-an-older-ir).
