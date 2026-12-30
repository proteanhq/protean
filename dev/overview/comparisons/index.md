# Comparisons

Protean is an opinionated Python framework for building event-driven applications with Domain-Driven Design. FastAPI with SQLAlchemy, Django, the `eventsourcing` library, KurrentDB, Axon Framework and Marten each provide some of the same building blocks.

______________________________________________________________________

## Summary

"None documented" means that the linked documentation describes no such feature. The linked pages were checked in December 2026.

| Tool                        | Language                                                                                                   | License                                                                                                                              | Event store                                                                                                                                              | Unit of work                                                                                                                                                                                                       | Projections                                                                                                                        | Process managers                                                                                                                                                        |
| --------------------------- | ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Protean**                 | Python                                                                                                     | [Apache 2.0](https://github.com/proteanhq/protean/blob/main/LICENSE)                                                                 | [In memory, MessageDB or a SQL database](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md)                                          | [Yes](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md)                                                                                                                                    | [Yes](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md)                                                | [Yes](https://docs.proteanhq.com/dev/concepts/building-blocks/process-managers/index.md)                                                                                |
| **FastAPI with SQLAlchemy** | [Python](https://fastapi.tiangolo.com/)                                                                    | [MIT](https://github.com/fastapi/fastapi/blob/master/LICENSE) and [MIT](https://github.com/sqlalchemy/sqlalchemy/blob/main/LICENSE)  | None documented ([FastAPI](https://fastapi.tiangolo.com/features/), [SQLAlchemy](https://docs.sqlalchemy.org/en/20/contents.html))                       | [SQLAlchemy `Session`](https://docs.sqlalchemy.org/en/20/orm/session_basics.html#what-does-the-session-do)                                                                                                         | None documented ([FastAPI](https://fastapi.tiangolo.com/features/), [SQLAlchemy](https://docs.sqlalchemy.org/en/20/contents.html)) | None documented ([FastAPI](https://fastapi.tiangolo.com/features/), [SQLAlchemy](https://docs.sqlalchemy.org/en/20/contents.html))                                      |
| **Django**                  | [Python](https://www.djangoproject.com/)                                                                   | [BSD](https://github.com/django/django/blob/main/LICENSE)                                                                            | [None documented](https://docs.djangoproject.com/en/stable/contents/)                                                                                    | [None documented](https://docs.djangoproject.com/en/stable/contents/). [`atomic()`](https://docs.djangoproject.com/en/stable/topics/db/transactions/#django.db.transaction.atomic) groups queries in a transaction | [None documented](https://docs.djangoproject.com/en/stable/contents/)                                                              | [None documented](https://docs.djangoproject.com/en/stable/contents/)                                                                                                   |
| **`eventsourcing`**         | [Python](https://pypi.org/project/eventsourcing/)                                                          | [BSD](https://github.com/pyeventsourcing/eventsourcing/blob/main/LICENSE)                                                            | [In memory, SQLite or PostgreSQL](https://eventsourcing.readthedocs.io/en/stable/topics/persistence.html), and others through extensions                 | [`Application.save()`](https://eventsourcing.readthedocs.io/en/stable/topics/application.html) records the events of several aggregates together                                                                   | [Yes](https://eventsourcing.readthedocs.io/en/stable/topics/projection.html)                                                       | [Process applications](https://eventsourcing.readthedocs.io/en/stable/topics/system.html), each with a `policy()`                                                       |
| **KurrentDB**               | [Clients for Python, Node.js, Java, .NET, Go and Rust](https://docs.kurrent.io/server/latest/quick-start/) | [Kurrent License v1](https://docs.kurrent.io/server/latest/quick-start/), which the OSI has not approved                             | [KurrentDB is the event store](https://docs.kurrent.io/server/latest/quick-start/)                                                                       | [None documented](https://docs.kurrent.io/server/latest/features/). [`multi_append_to_stream()`](https://docs.kurrent.io/clients/python/v1.3/appending-events.html) appends to several streams atomically          | [In the server, built in or written in JavaScript](https://docs.kurrent.io/server/latest/features/projections/)                    | [None documented](https://docs.kurrent.io/server/latest/features/)                                                                                                      |
| **Axon Framework 5.4**      | [Java and Kotlin, on the JVM](https://docs.axoniq.io/axon-framework-reference/5.4/framework-comparison/)   | [Apache 2.0](https://docs.axoniq.io/axon-framework-reference/5.4/framework-comparison/), with commercial modules in Axoniq Framework | [In memory or JPA](https://docs.axoniq.io/axon-framework-reference/5.4/events/infrastructure/). Axon Server and PostgreSQL storage need Axoniq Framework | [Yes](https://docs.axoniq.io/axon-framework-reference/5.4/messaging-concepts/processing-context/)                                                                                                                  | [Event handlers](https://docs.axoniq.io/axon-framework-5-getting-started/5.4/implement-read-model/) update read models             | [Written as event handlers](https://docs.axoniq.io/saga-guide/5.4/), or [Workflows](https://docs.axoniq.io/axon-framework-reference/5.4/workflows/) in Axoniq Framework |
| **Marten**                  | [.NET](https://martendb.io/)                                                                               | [MIT](https://github.com/JasperFx/marten/blob/master/LICENSE)                                                                        | [PostgreSQL](https://martendb.io/)                                                                                                                       | [`IDocumentSession`](https://martendb.io/documents/sessions#unit-of-work-mechanics)                                                                                                                                | [Yes](https://martendb.io/events/projections/)                                                                                     | [Sagas in Wolverine](https://wolverinefx.net/guide/durability/marten/sagas.html), a separate library                                                                    |

______________________________________________________________________

## FastAPI with SQLAlchemy

FastAPI is a [web framework for building APIs with Python](https://fastapi.tiangolo.com/), under the MIT license. It [does not require a SQL database](https://fastapi.tiangolo.com/tutorial/sql-databases/). Many applications pair it with SQLAlchemy, a [SQL toolkit and object-relational mapper](https://docs.sqlalchemy.org/en/20/intro.html#overview). A SQLAlchemy mapped class [typically maps to one database table](https://docs.sqlalchemy.org/en/20/orm/quickstart.html#declare-models). The `Session` tracks changes to mapped objects [as a unit of work](https://docs.sqlalchemy.org/en/20/orm/session_basics.html#what-does-the-session-do).

In Protean, you declare aggregates, value objects, commands, events and handlers as classes. Protean checks the [invariants](https://docs.proteanhq.com/dev/concepts/foundations/invariants/index.md) of an aggregate on every assignment, or at the end of an `atomic_change` block. A [repository](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md) saves the aggregate.

A Protean aggregate is a domain class. The database adapter derives a table from it. A [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) changes that table when you need a different layout.

Protean's relational database adapters use SQLAlchemy. See [Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md) for the list. A FastAPI application calls a Protean domain through the [FastAPI integration](https://docs.proteanhq.com/dev/guides/fastapi/index.md).

Choose FastAPI with SQLAlchemy instead when your API mostly reads and writes rows and has few business rules.

______________________________________________________________________

## Django

Django is a [high-level Python web framework](https://www.djangoproject.com/), under a BSD license. It includes an [admin interface](https://docs.djangoproject.com/en/stable/ref/contrib/admin/) generated from your models. Each model [maps to a single database table](https://docs.djangoproject.com/en/stable/topics/db/models/). Django [commits each query to the database](https://docs.djangoproject.com/en/stable/topics/db/transactions/) unless a transaction is active, and `atomic()` opens a transaction. Saving a model [does not call its `full_clean()` validation](https://docs.djangoproject.com/en/stable/ref/models/instances/#validating-objects).

A Protean aggregate checks its fields and invariants on every change, so an invalid aggregate cannot be saved. Protean has no admin interface, templates or user accounts.

Choose Django instead when you need server-rendered pages, user accounts and an admin interface over database tables.

______________________________________________________________________

## The `eventsourcing` library

`eventsourcing` is [a Python library for implementing event sourcing](https://pypi.org/project/eventsourcing/), under the BSD license. It provides an [`Aggregate` base class for event-sourced aggregates](https://eventsourcing.readthedocs.io/en/stable/topics/domain.html#eventsourcing.domain.Aggregate) and immutable [domain events](https://eventsourcing.readthedocs.io/en/stable/topics/domain.html). Its `Application` class has a [repository](https://eventsourcing.readthedocs.io/en/stable/topics/application.html#repository) and takes [snapshots](https://eventsourcing.readthedocs.io/en/stable/topics/application.html#snapshotting). The library stores events in memory, in [SQLite or in PostgreSQL](https://eventsourcing.readthedocs.io/en/stable/topics/persistence.html#postgres-module). Extension projects add other stores, such as KurrentDB and DynamoDB. A [projection runner](https://eventsourcing.readthedocs.io/en/stable/topics/projection.html) processes events into views. A [system of process applications](https://eventsourcing.readthedocs.io/en/stable/topics/system.html) combines applications into an event-driven system.

Both projects are Python, and both store aggregates as event streams. In Protean, event sourcing is an option on each aggregate. One aggregate can be [event-sourced](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md) while another aggregate in the same domain stores its current state in a database.

Protean declares [commands](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/index.md) and [command handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/index.md) as domain elements. Projectors update [projections](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md). [Process managers](https://docs.proteanhq.com/dev/concepts/building-blocks/process-managers/index.md) coordinate work across aggregates. The [server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md) processes commands and events in the background.

Choose `eventsourcing` instead when every aggregate is event-sourced and you want a library that you assemble into your own application structure.

______________________________________________________________________

## KurrentDB

KurrentDB is an event database, [formerly named EventStoreDB](https://github.com/kurrent-io/KurrentDB). Its source is available under the [Kurrent License v1, which is not an OSI-approved open source license](https://docs.kurrent.io/server/latest/quick-start/). Some features need a license key. Applications in any language with a client [append events to streams](https://docs.kurrent.io/clients/python/v1.3/appending-events.html), and an append can require that the stream is at an expected revision. The server runs [projections](https://docs.kurrent.io/server/latest/features/projections/), which are built in or written in JavaScript, and [persistent subscriptions](https://docs.kurrent.io/server/latest/features/persistent-subscriptions.html) deliver events to groups of consumers.

KurrentDB stores events, and your application supplies the domain model. Protean supplies the domain model and stores its events through an [event store adapter](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md). Protean has no KurrentDB adapter.

Choose KurrentDB instead when services in several languages share one event store and each service has its own domain code.

______________________________________________________________________

## Axon Framework

Axon Framework is [an open source framework for message-driven, event-sourced applications](https://docs.axoniq.io/axon-framework-reference/5.4/framework-comparison/) on the JVM. This section describes version 5.4. Axon Framework is under the Apache License 2.0. Its vendor [sells additional modules as a separate commercial product](https://docs.axoniq.io/axon-framework-reference/5.4/framework-comparison/), Axoniq Framework.

Axon Framework [integrates with Spring Boot](https://docs.axoniq.io/axon-framework-reference/5.4/spring-boot-integration/). [Commands are messages](https://docs.axoniq.io/axon-framework-reference/5.4/commands/) that express an intent to change state, and [event handlers](https://docs.axoniq.io/axon-framework-reference/5.4/events/event-handlers/) react to events. A [processing context](https://docs.axoniq.io/axon-framework-reference/5.4/messaging-concepts/processing-context/) makes the processing of a message atomic. Axon Framework stores events [in memory or in a JPA data source](https://docs.axoniq.io/axon-framework-reference/5.4/events/infrastructure/). Axoniq Framework adds storage in Axon Server and PostgreSQL. In Axon Framework, you write a [process manager as an event handler](https://docs.axoniq.io/saga-guide/5.4/). [Workflows](https://docs.axoniq.io/axon-framework-reference/5.4/workflows/) also coordinate long-running processes. They are part of Axoniq Framework and need a license for production use.

Protean has the same building blocks in Python. It has aggregates, commands, command handlers, events and event handlers. It also has a [unit of work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md), [snapshots](https://docs.proteanhq.com/dev/guides/change-state/snapshots/index.md) for event-sourced aggregates, and process managers for long-running processes.

Protean stores events through its event store port and publishes messages through its broker port. Each port has an in-memory adapter for tests and development, and adapters for real services, listed in [Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md).

Choose Axon Framework instead when your team builds on the JVM, or needs commercial support from the vendor.

______________________________________________________________________

## Marten

Marten is a [.NET transactional document database and event store on PostgreSQL](https://martendb.io/), under the MIT license. It [stores .NET objects as JSON documents](https://martendb.io/documents/#marten-as-document-db). Marten [records events in streams](https://martendb.io/events/#what-is-event-sourcing). Each stream represents a single aggregate. The `IDocumentSession` is [the unit of work for transactional updates](https://martendb.io/documents/sessions#unit-of-work-mechanics).

Marten runs [projections](https://martendb.io/events/projections/#projection-lifecycles) in three lifecycles:

- **Inline**: In the same unit of work that records the events.
- **Async**: In a background process. The [async daemon](https://martendb.io/events/projections/async-daemon) runs these projections.
- **Live**: On demand, in memory.

In Protean, you choose the storage through adapters. An event-sourced aggregate keeps its events in the configured event store. A [projection](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md) can be stored in a database or in a cache. [Adapters](https://docs.proteanhq.com/dev/reference/adapters/index.md) lists the stores for each port. Protean runs projectors in the same process when [event processing](https://docs.proteanhq.com/dev/reference/configuration/#event_processing) is set to `sync`. The [server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md) runs them when event processing is `async`.

Choose Marten instead when your application is on .NET and PostgreSQL is its only database.

______________________________________________________________________

## Related reading

- [Why Protean?](https://docs.proteanhq.com/dev/overview/why-protean/index.md): The four capabilities Protean is built around.
- [Applicability charter](https://docs.proteanhq.com/dev/overview/applicability/index.md): The systems Protean is built for, and the ones it is not.
