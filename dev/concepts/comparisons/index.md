# Comparisons

Protean is an opinionated Python framework for building event-driven applications with Domain-Driven Design. Four other systems provide some of the same building blocks: FastAPI with SQLAlchemy, the `eventsourcing` library, Axon Framework and Marten.

______________________________________________________________________

## FastAPI with SQLAlchemy

FastAPI is a [web framework for building APIs with Python](https://fastapi.tiangolo.com/), under the MIT license. It [does not require a SQL database](https://fastapi.tiangolo.com/tutorial/sql-databases/). Many applications pair it with SQLAlchemy, a [SQL toolkit and object-relational mapper](https://docs.sqlalchemy.org/en/20/intro.html#overview). A SQLAlchemy mapped class [typically maps to one database table](https://docs.sqlalchemy.org/en/20/orm/quickstart.html#declare-models). The `Session` tracks changes to mapped objects [as a unit of work](https://docs.sqlalchemy.org/en/20/orm/session_basics.html#what-does-the-session-do).

In Protean, you declare aggregates, value objects, commands, events and handlers as classes. Protean checks the [invariants](https://docs.proteanhq.com/dev/concepts/foundations/invariants/index.md) of an aggregate on every assignment, or at the end of an `atomic_change` block. A [repository](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md) saves the aggregate.

A Protean aggregate is a domain class. The database adapter derives a table from it. A [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) changes that table when you need a different layout.

Protean's relational database adapters use SQLAlchemy. See [Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md) for the list. A FastAPI application calls a Protean domain through the [FastAPI integration](https://docs.proteanhq.com/dev/guides/fastapi/index.md).

______________________________________________________________________

## The `eventsourcing` library

`eventsourcing` is [a Python library for implementing event sourcing](https://pypi.org/project/eventsourcing/), under the BSD license. It provides an [`Aggregate` base class for event-sourced aggregates](https://eventsourcing.readthedocs.io/en/stable/topics/domain.html#eventsourcing.domain.Aggregate) and immutable [domain events](https://eventsourcing.readthedocs.io/en/stable/topics/domain.html). Its `Application` class has a [repository](https://eventsourcing.readthedocs.io/en/stable/topics/application.html#repository) and takes [snapshots](https://eventsourcing.readthedocs.io/en/stable/topics/application.html#snapshotting). The library stores events in memory, in [SQLite or in PostgreSQL](https://eventsourcing.readthedocs.io/en/stable/topics/persistence.html#postgres-module). A [projection runner](https://eventsourcing.readthedocs.io/en/stable/topics/projection.html) processes events into views. A [system of process applications](https://eventsourcing.readthedocs.io/en/stable/topics/system.html) combines applications into an event-driven system.

Both projects are Python, and both store aggregates as event streams. In Protean, event sourcing is an option on each aggregate. One aggregate can be [event-sourced](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md) while another aggregate in the same domain stores its current state in a database.

Protean declares [commands](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/index.md) and [command handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/index.md) as domain elements. Projectors update [projections](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md). [Process managers](https://docs.proteanhq.com/dev/concepts/building-blocks/process-managers/index.md) coordinate work across aggregates. The [server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md) processes commands and events in the background.

______________________________________________________________________

## Axon Framework

Axon Framework is [a framework for building evolutionary, event-driven microservice systems](https://github.com/AxonFramework/AxonFramework) on the JVM, under the Apache License 2.0. AxonIQ [sells additional modules as a separate commercial product](https://docs.axoniq.io/axon-framework-reference/5.4/framework-comparison/), Axoniq Framework. Axon Framework [integrates with Spring Boot](https://docs.axoniq.io/axon-framework-reference/5.4/spring-boot-integration/). In Axon, [commands are messages](https://docs.axoniq.io/axon-framework-reference/5.4/commands/) that express an intent to change state.

The Axon Framework 4 reference documents [aggregates](https://docs.axoniq.io/axon-framework-reference/4.12/axon-framework-commands/modeling/aggregate/), [event handlers](https://docs.axoniq.io/axon-framework-reference/4.12/events/event-handlers/), [sagas](https://docs.axoniq.io/axon-framework-reference/4.12/sagas/) for long-running business transactions, a [unit of work](https://docs.axoniq.io/axon-framework-reference/4.12/messaging-concepts/unit-of-work/) and [snapshots](https://docs.axoniq.io/axon-framework-reference/4.12/tuning/event-snapshots/#_snapshotting). Axon stores events in [Axon Server](https://docs.axoniq.io/axon-server-reference/v2026.1/), an event store and message delivery system. Axon can also store events in a [JPA data source](https://docs.axoniq.io/axon-framework-reference/4.12/events/infrastructure/#JpaEventStorageEngine).

Protean has the same building blocks in Python. It has aggregates, commands, command handlers, events and event handlers. It also has a [unit of work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md), [snapshots](https://docs.proteanhq.com/dev/guides/change-state/snapshots/index.md) for event-sourced aggregates, and process managers for long-running processes.

Protean stores events through its event store port and publishes messages through its broker port. Each port has an in-memory adapter for tests and development, and adapters for real services, listed in [Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md).

______________________________________________________________________

## Marten

Marten is a [.NET transactional document database and event store on PostgreSQL](https://martendb.io/), under the MIT license. It [stores .NET objects as JSON documents](https://martendb.io/documents/#marten-as-document-db). Marten [records events in streams](https://martendb.io/events/#what-is-event-sourcing). Each stream represents a single aggregate. The `IDocumentSession` is [the unit of work for transactional updates](https://martendb.io/documents/sessions#unit-of-work-mechanics).

Marten runs [projections](https://martendb.io/events/projections/#projection-lifecycles) in three lifecycles:

- **Inline**: In the same unit of work that records the events.
- **Async**: In a background process. The [async daemon](https://martendb.io/events/projections/async-daemon) runs these projections.
- **Live**: On demand, in memory.

In Protean, you choose the storage through adapters. An event-sourced aggregate keeps its events in the configured event store. A [projection](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md) can be stored in a database or in a cache. [Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md) lists the stores for each port. Protean runs projectors in the same process when [event processing](https://docs.proteanhq.com/dev/reference/configuration/#event_processing) is set to `sync`. The [server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md) runs them when event processing is `async`.

______________________________________________________________________

## Related reading

- [Why Protean?](https://docs.proteanhq.com/dev/why-protean/index.md): The four capabilities Protean is built around.
- [Applicability charter](https://docs.proteanhq.com/dev/reference/applicability/index.md): The systems Protean is built for, and the ones it is not.
