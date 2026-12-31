---
table: cli
order: 60
---
**`protean dlq replay` exits 1 when the replay fails**

`protean dlq replay` exits 1 when it prints "Failed to replay message".
In 0.18 it exited 0.

---fix---

In a script, treat exit code 1 as a failed command and check the output for the reason.
See [Error handling](../../reference/cli/data/dlq.md#error-handling).
