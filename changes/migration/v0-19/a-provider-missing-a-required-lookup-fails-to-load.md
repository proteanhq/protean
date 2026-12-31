---
table: adapter-authors
order: 230
---
**A provider missing a required lookup fails to load**

A provider class that lacks a lookup in `REQUIRED_LOOKUPS`, or registers one as a class that does not subclass `LookupPort`, raises `ConfigurationError` that names the provider and the lookups when the registry loads it.

---fix---

Register every missing lookup with `@YourProvider.register_lookup`, and make each lookup class subclass `LookupPort`.
A provider that implements the port without `RegisterLookupMixin` defines the class method `get_lookups()`.
