---
table: adapter-authors
order: 40
---
**Capability flags choose the claim and bounded-delete paths**

The `DAO` service ignores a custom DAO's `_claim`, `_claim_candidates` and `_delete_top` and picks the path from the provider's flags.
A flag declared for a DAO class that does not subclass its port raises `ConfigurationError`.
The error comes at table registration for a SQL provider, and at the first use of a repository otherwise.

---fix---

Rename each override to `claim`, `claim_candidates` or `delete_top`, add the `session` first argument, subclass its port and declare its flag, as [Declare capabilities](../write-an-adapter/database.md#declare-capabilities) shows.
A provider that declares `NATIVE_CLAIM` with `TRANSACTIONS` or `SIMULATED_TRANSACTIONS` also overrides `claim_savepoint()` on its DAO class.
A provider that subclasses `SADatabase` directly adds the flags its dialect provider declares.
