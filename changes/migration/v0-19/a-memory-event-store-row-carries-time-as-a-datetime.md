---
table: persistence
order: 370
---
**A memory event store row carries `time` as a `datetime`**

A raw row from the memory event store carries `time` as a `datetime`, as on Message DB.
`datetime.fromisoformat(row["time"])` raises `TypeError`.

---fix---

Use `row["time"]` directly.
