---
table: domain-model
order: 430
---
**A process manager no longer gets an `id` field**

A process manager has no `id` field, and passing `auto_add_id_field` raises `ConfigurationError`.
Two instances with no correlation value are unequal.
`protean ir check` reports a committed IR as stale for a domain with a process manager.

---fix---

Read the correlation field, such as `pm.order_id`, in place of `pm.id`, and remove `auto_add_id_field`.
An instance started before 0.19 saved its correlation value under `id`, and Protean does not rerun its start handler.
If that handler did not assign `order_id`, `pm.order_id` is `None` after the upgrade: declare `id: str = auto(identifier=True)` and keep reading `pm.id` until every such instance has completed.
Regenerate `.protean/ir.json` ([checklist](#upgrade-checklist)).
See [`ProcessManager`](../../reference/domain-elements/element-bases.md#process-manager).
