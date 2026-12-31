---
table: adapter-authors
order: 280
---
**The port modules and `protean.infra` declare `__all__`**

A star import from a `protean.port.*` module or `protean.infra` brings in only the names the [export index](../../reference/stable-surface.md#export-index) lists.
Constants such as `DLQ_SUFFIX` and helpers such as `parse_dlq_entry` are left out.

---fix---

Import such a name by name.
