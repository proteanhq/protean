---
table: adapter-authors
order: 50
---
**A claim advances the row's version**

With a custom provider that declares `NATIVE_CLAIM` and a `claim` that leaves `_version` unchanged, a stale outbox worker can release or fail a row another worker holds, and the row can be published twice.

---fix---

Make the DAO's `claim` add one to `_version` on each claimed row and return the rows with the new value.
