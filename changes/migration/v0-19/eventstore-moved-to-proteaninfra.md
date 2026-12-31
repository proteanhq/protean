---
table: persistence
order: 360
---
**`EventStore` moved to `protean.infra`**

Importing `EventStore` from `protean.adapters.event_store` fails.
`domain.event_store` has no `store` property.
`BaseEventStore._last_event_of_type` and `BaseEventStore._events_of_type` are removed.

---fix---

Import `EventStore` from `protean.infra`.
Call each method you called on `domain.event_store.store` on `domain.event_store` itself, and call `clear()` in place of `_data_reset()`.
The [call table](#event-store-calls-before-and-after) maps each call.
To find the events of one type, call `domain.event_store.read_all(stream)` and filter on `message.metadata.headers.type`.
