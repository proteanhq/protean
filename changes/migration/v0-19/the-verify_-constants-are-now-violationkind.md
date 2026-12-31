---
table: persistence
order: 420
---
**The `VERIFY_*` constants are now `ViolationKind`**

The six `VERIFY_*` constants on the event store adapter class are gone.
`IntegrityViolation.kind` is a `ViolationKind` member, which equals the old string.

---fix---

Compare `violation.kind` with a `ViolationKind` member from `protean.infra`, such as `ViolationKind.POSITION_GAP`.
A comparison with a plain string such as `"position_gap"` keeps working.
