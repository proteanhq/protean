---
table: adapter-authors
order: 370
---
**A custom database adapter receives a set as a sorted list**

A custom database adapter receives the value of a `set[T]` field as a sorted `list` on save, in `update_all()` and as a filter value.
An item `-0.0` arrives as `0.0`.

---fix---

Accept a `list` where the adapter accepted a `set`.
Return stored items as a `list` or a `set`.
Save again each record the adapter stored as an ordered list.
