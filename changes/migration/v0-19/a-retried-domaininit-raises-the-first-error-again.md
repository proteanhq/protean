---
table: domain-model
order: 90
---
**A retried `domain.init()` raises the first error again**

A second call to `domain.init()` after a failed one raises the same error as the first.
`init()` rebuilds the handler maps of every command handler, projector, query handler and process manager.

---fix---

Fix the handler that the error names, then call `init()` again.
