---
table: persistence
order: 40
---
**Elasticsearch schema commands cover the outbox and skip abstract elements**

The Elasticsearch provider's `drop_schema()` and `clear()` delete and empty the outbox and `processed_message` indexes.
`create_schema()`, `clear()` and `drop_schema()` skip abstract aggregates, entities and projections.

---fix---

Delete by hand any index an earlier `create_schema()` made for an abstract element.
Check tests that call `clear()` or `drop_schema()` with the outbox on.
