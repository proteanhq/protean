---
table: adapter-authors
order: 70
---
**The Unit of Work flushes and commits through the provider**

The Unit of Work calls the provider's `flush(session)`, `commit(session)` and `rollback(session)` and never calls `begin()` on a session.
An error other than `ExpectedVersionError` or `ConfigurationError` becomes `TransactionError`.

---fix---

Define `flush(session)` on the provider when sessions write before commit.
Return a session with its transaction open from `get_session()`.
Raise `ExpectedVersionError` from `flush` or `commit` for a version conflict.
