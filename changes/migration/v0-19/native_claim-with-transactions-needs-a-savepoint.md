---
table: adapter-authors
---
**`NATIVE_CLAIM` with transactions needs a savepoint**

A custom provider that declares `NATIVE_CLAIM` with `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` raises `ConfigurationError` on the first repository use when its DAO class does not override `claim_savepoint()`.

---fix---

Override `claim_savepoint(session)` on the DAO class to return a context manager that opens a savepoint and rolls it back when the block raises.
When the database has no savepoints, stop declaring `NATIVE_CLAIM`, and the `DAO` service runs the portable claim.
[Declare capabilities](../write-an-adapter/database.md#declare-capabilities) describes the rule.
