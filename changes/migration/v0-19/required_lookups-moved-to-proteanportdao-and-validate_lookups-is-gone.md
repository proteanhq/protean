---
table: adapter-authors
order: 220
---
**`REQUIRED_LOOKUPS` moved to `protean.port.dao`, and `validate_lookups()` is gone**

`BaseProvider.REQUIRED_LOOKUPS` and `BaseProvider.validate_lookups()` are gone.
Setting `REQUIRED_LOOKUPS` on a provider subclass no longer changes which lookups the registry requires.

---fix---

Import `REQUIRED_LOOKUPS` from `protean.port.dao`.
List the missing lookups with `sorted(REQUIRED_LOOKUPS - set(YourDatabase.get_lookups()))`.
