---
table: persistence
order: 110
---
**A chained query call keeps the limit as it was set**

`filter()`, `exclude()`, `order_by()`, `offset()` and `only()` keep a `None` or 0 limit.
`limit(None).filter(...)` returns every match, at most 10000 on Elasticsearch, and `delete()` on that query removes every match.

---fix---

Call `limit()` with a number where code relied on the default limit after `limit(None)`.
Call `limit(None)` to fetch every record where code chained a call after `limit(0)`.
