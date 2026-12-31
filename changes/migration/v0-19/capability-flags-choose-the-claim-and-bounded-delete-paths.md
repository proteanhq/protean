---
table: adapter-authors
order: 40
---
**Capability flags choose the claim and bounded-delete paths**

The `DAO` service ignores a custom DAO's `_claim`, `_claim_candidates` and `_delete_top` and picks the path from the provider's flags.
A flag declared for a DAO class that does not subclass its port raises `ConfigurationError` on the first repository use.

---fix---

Rename each override to `claim`, `claim_candidates` or `delete_top`, add the `session` first argument, subclass its port and declare its flag, as [Declare capabilities](../write-an-adapter/database.md#declare-capabilities) shows.
A provider that subclasses `SADatabase` directly adds the flags its dialect provider declares.
