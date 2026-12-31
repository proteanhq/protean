---
table: adapter-authors
order: 270
---
**`BaseEventStore` is removed, and event store adapters implement `EventStorePort`**

Importing `BaseEventStore` from `protean.port.event_store` fails.
The adapter no longer has `read`, `append`, `load_aggregate` or `verify`.

---fix---

Subclass `EventStorePort`, set `name`, `domain` and `config` in `__init__`, and implement `snapshot_streams()`.
Call the removed methods on `domain.event_store` ([table](#eventstore-moved-to-proteaninfra)).
