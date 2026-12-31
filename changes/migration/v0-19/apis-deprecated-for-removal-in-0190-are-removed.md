---
table: domain-model
order: 20
---
**APIs deprecated for removal in 0.19.0 are removed**

Code that uses an API 0.18 scheduled for removal in 0.19.0 raises `ConfigurationError`, `ImportError`, `AttributeError` or `TypeError`.
These are `is_event_sourced=`, `published` on a command, `Method`, `Nested`, `pickled=` on `List` and `protean.utils.*` shims.

---fix---

Use `event_sourced=` in place of `is_event_sourced=`.
Remove `published` on commands, `Method`, `Nested`, `pickled=` on `List` and the `protean.utils.*` shim imports.
