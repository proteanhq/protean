---
table: ir-and-schemas
order: 120
---
**New in `ir diff`: moving an event's Protobuf field numbers is breaking**

`ir diff` reports a breaking `field_number_changed` when an event keeps its `__version__` and a kept field gets a different Protobuf number.
A gate on `protean ir diff` or the `protean-check-compat` hook fails.

---fix---

Bump the event's `__version__` and register an upcaster for the old version, which may return the payload unchanged ([Breaking change rules](../../reference/compatibility/index.md#breaking-change-rules)).
