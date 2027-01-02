---
table: domain-model
---
**A second `init()` logs no warning for generated classes**

A test or an alert that expects a "Replacing Element" warning for a class Protean generates, such as `DefaultOutbox`, no longer finds one after a second `domain.init()`.
In 0.18, the `protean.domain.registry` logger wrote this record at `WARNING`.

---fix---

Remove the check, or set the [`protean.domain.registry`](../../reference/logging.md#proteandomainregistry) logger to `DEBUG` and look for the record at that level.
