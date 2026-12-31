---
table: server
order: 430
---
**A query outside a domain context follows the `[logging]` settings**

A query handler that `domain.dispatch()` runs outside a domain context can log at `WARNING` where 0.18 logged at `INFO`, or the reverse. 0.18 used the built-in defaults of the three slow-handler and slow-query keys in place of the domain's `[logging]` settings.

---fix---

Check [`slow_handler_threshold_ms` and `slow_query_threshold_ms`](../../reference/logging.md#logging-config-section) if you alert on slow queries that run outside a domain context.
