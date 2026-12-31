---
table: persistence
order: 400
---
**Import `IntegrityReport` and `IntegrityViolation` from `protean.infra`**

Importing `IntegrityReport` or `IntegrityViolation` from `protean.port.event_store` fails.

---fix---

Import both from `protean.infra`.
Call `domain.event_store.verify()` to run the check.
