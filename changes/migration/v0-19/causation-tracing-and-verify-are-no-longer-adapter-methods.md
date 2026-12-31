---
table: persistence
order: 410
---
**Causation tracing and `verify()` are no longer adapter methods**

Calling `trace_causation`, `trace_effects`, `build_causation_tree` or `verify` on an event store adapter raises `AttributeError`.

---fix---

Call the method on `domain.event_store`.
For another adapter, call `integrity.verify(adapter)` or `causation.build_causation_tree(adapter, correlation_id)` from `protean.infra`.
