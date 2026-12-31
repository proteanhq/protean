---
table: adapter-authors
order: 30
---
**Adapter registries moved to `protean.infra`**

Importing `registry` from `protean.port.provider`, `protean.port.broker`, `protean.adapters.repository` or `protean.adapters.broker` raises `ImportError`.
`EVENT_STORE_PROVIDERS` and `CACHE_PROVIDERS` are removed.
An unknown name in `[event_store]` or `[caches.<name>]` raises `ConfigurationError` from `Domain.init()`.
The unknown-name message reads the same on every port, such as `Unknown database provider 'x'. Available: memory, sqlite.` A database provider class that fails to import gives a message that begins `Failed to load database provider 'x'`.
An adapter class with an unimplemented abstract member raises `ConfigurationError` from `Domain.init()` in place of `TypeError`.

---fix---

Call `register()` on `databases` or `brokers` from `protean.infra`.
Register an event store or cache through an entry point in the `protean.event_stores` or `protean.caches` group, as [Write an Event-Store Adapter](../write-an-adapter/event-store.md) shows.
Update code that matches the old texts `Available providers:`, `Broker 'x' is not registered` or `Failed to load provider 'x'`.
