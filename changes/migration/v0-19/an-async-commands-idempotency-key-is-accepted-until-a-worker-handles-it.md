---
table: server
order: 100
---
**An async command's idempotency key is `accepted` until a worker handles it**

With `command_processing = "async"`, `domain.idempotency_store.check(key)` returns the status `accepted` until a worker handles the command. 0.18 recorded `success` before any handler ran.
A result that 0.18 recorded as `True` is now the command's position, or is absent.

---fix---

Accept both `accepted` and `success` where code reads the status to find a submitted command.
Wait for `success` where it needs a handled command.
Update code that compares the result with `True`.
The [`idempotency` reference](../../reference/configuration/index.md#idempotency) gives each status and its result.
