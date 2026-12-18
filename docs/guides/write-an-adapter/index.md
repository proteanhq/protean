# Write an Adapter

A contributor adds an adapter to Protean in Protean's own repository. The
conformance suites these guides run live there too, under
`tests/conformance/event_store/`, `tests/conformance/cache/`,
`tests/conformance/broker/` and `tests/conformance/database/`.

Each guide registers the adapter class with Protean's adapter registry under a
provider name. When Protean loads a registered class that leaves an abstract
method or property of its Port unimplemented, the registry raises
`ConfigurationError` and names each missing member. An installed
package's entry point replaces a class registered earlier under the same name,
and Protean logs a warning when it does.

- [Write an Event-Store Adapter](event-store.md): implement `EventStorePort`
  for a new event store.
- [Write a Cache Adapter](cache.md): implement `CachePort` for a new cache.
- [Write a Broker Adapter](broker.md): implement `BrokerPort` for a new
  broker.
- [Write a Database Adapter](database.md): implement the database Ports for a
  new database.
