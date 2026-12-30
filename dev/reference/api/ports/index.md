# Ports

Abstract interface contracts for infrastructure adapters. Ports define the boundary between the domain and external infrastructure.

For concrete adapter documentation, see [Adapters Reference](https://docs.proteanhq.com/dev/reference/adapters/index.md).

- **DatabasePort**

  ______________________________________________________________________

  Database provider interface for persistence adapters.

  [DatabasePort](https://docs.proteanhq.com/dev/reference/api/ports/database/index.md)

- **BrokerPort**

  ______________________________________________________________________

  Message broker interface for event distribution.

  [BrokerPort](https://docs.proteanhq.com/dev/reference/api/ports/broker/index.md)

- **EventStorePort**

  ______________________________________________________________________

  Event store interface for event-sourced persistence, which event store adapters implement.

  [EventStorePort](https://docs.proteanhq.com/dev/reference/api/ports/event-store/index.md)

- **CachePort**

  ______________________________________________________________________

  Cache interface for read-optimized storage.

  [CachePort](https://docs.proteanhq.com/dev/reference/api/ports/cache/index.md)
