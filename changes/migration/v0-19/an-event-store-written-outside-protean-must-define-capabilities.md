---
table: adapter-authors
order: 20
---
**An event store written outside Protean must define `capabilities`**

An event store that subclasses `EventStorePort` and does not define `capabilities` raises `ConfigurationError` naming `capabilities` at `domain.init()`.
Creating an instance directly raises `TypeError`.

---fix---

Define a `capabilities` property that returns the `EventStoreCapabilities` flags the store guarantees.
See [What each event store guarantees](../../reference/adapters/eventstore/index.md#what-each-event-store-guarantees).
