---
table: domain-model
order: 460
---
**`process(..., asynchronous=True)` inside a Unit of Work waits for the commit**

In a `command_processing = "sync"` domain, `domain.process(command, asynchronous=True)` inside a Unit of Work returns `None` and runs the command after the commit, when the command has a registered handler.
A failure in that command raises `TransactionError` from the caller's `commit()`.
In a process manager, that error stops the remaining handler methods for the event, and the transition stays saved.
The stored command has `asynchronous` set to `False` in its metadata.

---fix---

Remove code that reads the return value inside a Unit of Work.
Read the command's changes after the commit, or call `process` without `asynchronous=True`.
Catch the command's error as `TransactionError` from `commit()`.
The [`command_processing` reference](../../reference/configuration/index.md#command_processing) states when Protean handles a command itself.
