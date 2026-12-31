---
table: domain-model
order: 490
---
**A handler with no method for a command or query raises `IncorrectUsageError`**

A direct call to `_handle` on a command handler or query handler with no method for the message raises `IncorrectUsageError`.
`domain.process` and the server are not affected.

---fix---

Catch `IncorrectUsageError` in place of `StopIteration` around a direct `_handle` call.
