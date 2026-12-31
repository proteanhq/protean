---
table: domain-model
order: 30
---
**State-based aggregates save their events only through `add()`**

Events raised on a state-based aggregate that was only read are not saved at commit, with no log and no error.
Events raised on an aggregate before its removal with `_dao.delete()` are not saved either.
Tests that expect such an event in the event store or the outbox fail.

---fix---

Call `repository.add()` on the aggregate after its last change, and again after any later change.
