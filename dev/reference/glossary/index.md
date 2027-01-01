# Glossary

Terms used throughout Protean and the patterns it implements: Domain-Driven Design, CQRS, and Event Sourcing. Terms are grouped by category and listed alphabetically within each group. Use the sidebar to jump to any term.

______________________________________________________________________

## Protean

### Always-Valid Domain

Protean's guarantee that a domain object never holds invalid state. Protean validates a value object when it is created, and it checks an aggregate's field constraints and invariants on every assignment. It rejects an assignment that breaks one of them, and the field keeps its previous value. Inside an `atomic_change` block, Protean checks the invariants when the block exits.

[Learn more →](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/index.md) | **See also**: [Invariant](#invariant), [Validation](#validation)

### Ambitious System

A system whose full shape you cannot see on the first day, and which has to grow over years without a rewrite each time it outgrows its design. Protean is built for ambitious systems in particular.

[Learn more →](https://docs.proteanhq.com/dev/overview/applicability/index.md)

### Intermediate Representation (IR)

A JSON document that Protean builds from a domain. It describes every element, its fields, the relationships between elements, and the handlers that process each command and event. Protean's tools read the IR to generate documentation and to detect breaking changes between two versions of a domain.

[Learn more →](https://docs.proteanhq.com/dev/reference/ir-specification/index.md) | **See also**: [Domain](#domain), [Schema](#schema)

______________________________________________________________________

## Domain-Driven Design

### Analysis Model

A conceptual artifact that bridges the gap between the real-world domain and the software implementation. The analysis model captures the core concepts, behaviors, and rules of the domain using DDD's tactical patterns (aggregates, entities, value objects, domain services) without prescribing technological details. It is developed collaboratively by domain experts and developers and serves as a blueprint for the system's design. The goal of DDD is to keep the analysis model and the code model aligned throughout the life of the project.

[Learn more →](https://docs.proteanhq.com/dev/concepts/foundations/analysis-model/index.md) | **See also**: [Domain Model](#domain-model), [Ubiquitous Language](#ubiquitous-language)

### Aggregate

A cluster of domain objects treated as a single unit for the purpose of data changes. Every aggregate has a root entity (the *aggregate root*) that controls access to its internals and enforces business rules, guaranteeing consistency within its boundary. In Protean, aggregates are declared as a subclass of `Aggregate`.

[Learn more →](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md) | **See also**: [Aggregate Root](#aggregate-root), [Entity](#entity), [Invariant](#invariant), [Transaction Boundary](#transaction-boundary)

### Aggregate Root

The root entity of an aggregate. The single entry point through which all external interactions with the aggregate occur. The aggregate root is responsible for enforcing invariants and ensuring consistency of the entire cluster. In Protean, the class declared on the `Aggregate` base serves as the aggregate root.

[Learn more →](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md) | **See also**: [Aggregate](#aggregate), [Entity](#entity)

### Bounded Context

A boundary within which a particular domain model is defined and applicable. Each bounded context has its own ubiquitous language and its own set of aggregates, entities, and value objects. The same real-world concept may be modeled differently in different bounded contexts.

[Learn more →](https://docs.proteanhq.com/dev/concepts/architecture/ddd/index.md) | **See also**: [Domain](#domain), [Ubiquitous Language](#ubiquitous-language)

### Domain

The sphere of knowledge and activity around which the business logic of an application revolves. In Protean, the `Domain` class also serves as the central registry that holds all domain elements and acts as the entry point for domain operations.

[Learn more →](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md) | **See also**: [Bounded Context](#bounded-context), [Domain Model](#domain-model)

### Domain Model

The representation of core business logic and rules expressed through aggregates, entities, value objects, domain services, and events. A well-crafted domain model captures the essential complexity of the business while remaining independent of infrastructure concerns.

[Learn more →](https://docs.proteanhq.com/dev/concepts/architecture/ddd/index.md) | **See also**: [Aggregate](#aggregate), [Entity](#entity), [Value Object](#value-object)

### Entity

An object defined primarily by its identity rather than its attributes. Two entities with the same attribute values are still distinct if they have different identities. Entities are mutable and can evolve over time. In Protean, entities are declared as a subclass of `Entity` and exist within an aggregate boundary.

[Learn more →](https://docs.proteanhq.com/dev/guides/domain-definition/entities/index.md) | **See also**: [Aggregate](#aggregate), [Identity](#identity), [Value Object](#value-object)

### Ubiquitous Language

A shared vocabulary developed collaboratively by domain experts and developers, used consistently in code, conversations, and documentation. The ubiquitous language ensures that the software model accurately reflects the business domain and reduces the risk of miscommunication.

[Learn more →](https://docs.proteanhq.com/dev/concepts/architecture/ddd/index.md) | **See also**: [Bounded Context](#bounded-context), [Domain Model](#domain-model)

### Value Object

An immutable object that represents a descriptive aspect of the domain with no conceptual identity. Value objects are defined entirely by their attributes, two value objects with the same attributes are considered equal. In Protean, value objects are declared as a subclass of `ValueObject`.

[Learn more →](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md) | **See also**: [Entity](#entity), [Field](#field)

______________________________________________________________________

## CQRS

### Command Query Responsibility Segregation (CQRS)

A design pattern that separates the models used for reading data (queries) from the models used for writing data (commands). This separation allows each side to be optimized independently. The write model enforces business rules while the read model is denormalized for fast queries. Protean supports CQRS through distinct command/query paths and projections.

[Learn more →](https://docs.proteanhq.com/dev/concepts/architecture/cqrs/index.md) | **See also**: [Read Model](#read-model), [Write Model](#write-model), [Projection](#projection)

### Eventual Consistency

A consistency model where different parts of the system may temporarily hold different views of the data, but will converge to a consistent state over time. In Protean, eventual consistency arises when aggregates communicate through domain events processed asynchronously by event handlers or projectors.

[Learn more →](https://docs.proteanhq.com/dev/concepts/architecture/cqrs/index.md) | **See also**: [Domain Event](#domain-event), [Projection](#projection), [Transaction Boundary](#transaction-boundary)

### Query

A request to retrieve data from the system without changing state. In CQRS, queries are handled by the read model, which is optimized for the specific data access patterns required by the application's consumers.

[Learn more →](https://docs.proteanhq.com/dev/concepts/architecture/cqrs/index.md) | **See also**: [Command Query Responsibility Segregation (CQRS)](#command-query-responsibility-segregation-cqrs), [Read Model](#read-model)

### Read Model

A data model optimized for querying and reading, separate from the write model. Read models are denormalized and shaped to match specific query needs, populated by processing domain events. In Protean, projections serve as read models.

[Learn more →](https://docs.proteanhq.com/dev/concepts/architecture/cqrs/index.md) | **See also**: [Projection](#projection), [Write Model](#write-model)

### Write Model

The model responsible for handling state changes and enforcing business rules. In CQRS, the write model processes commands and ensures all invariants are satisfied before persisting changes. In Protean, the aggregate and its surrounding domain model constitute the write model.

[Learn more →](https://docs.proteanhq.com/dev/concepts/architecture/cqrs/index.md) | **See also**: [Aggregate](#aggregate), [Command](#command), [Read Model](#read-model)

______________________________________________________________________

## Event Sourcing

### Concurrency Control

A mechanism for preventing conflicts when multiple processes attempt to modify the same aggregate simultaneously. Protean uses optimistic concurrency control through aggregate versioning. Each aggregate tracks a version number, and Protean checks it before persisting changes and rejects updates based on stale versions. When a version mismatch is detected, the framework raises `ExpectedVersionError`. In a `@handle` method that is not nested in another Unit of Work, Protean re-runs the handler with exponential backoff, each time in a fresh Unit of Work. When those retries run out on an asynchronous handler, the subscription's retry settings decide whether the message runs again.

[Learn more →](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md) | [Auto-retry config →](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry) | **See also**: [Aggregate](#aggregate), [Event Sourcing](#event-sourcing)

### Delta Event

A domain event that captures an incremental, specific change to an aggregate's state. Delta events describe *what changed* (e.g., `OrderItemAdded`, `PriceUpdated`) rather than the complete current state, making them useful for granular auditing and targeted reactions.

[Learn more →](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md) | **See also**: [Domain Event](#domain-event), [Fact Event](#fact-event)

### Event-Carried State Transfer

A pattern where domain events carry the complete state of an aggregate, allowing consumers to build their own local copies of the data without querying the source. This pattern reduces coupling between services and improves autonomy. In Protean, fact events enable this pattern.

[Learn more →](https://docs.proteanhq.com/dev/concepts/building-blocks/events/#fact-events) | **See also**: [Fact Event](#fact-event), [Projection](#projection)

### Event Sourcing

A persistence pattern in which an aggregate's state is stored as a sequence of immutable domain events rather than as a current-state snapshot. The aggregate's state at any point in time can be reconstructed by replaying its events from the beginning. In Protean, aggregates opt in with `event_sourced=True`.

[Learn more →](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md) | **See also**: [Event Store](#event-store), [Event Stream](#event-stream), [Replay](#replay), [Snapshot](#snapshot)

### Event Store

A specialized persistence mechanism that stores domain events as an append-only, immutable log. The event store is the system of record for event-sourced aggregates. It appends events and retrieves them by stream. Protean supports event store adapters such as Message DB.

[Learn more →](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md) | **See also**: [Event Sourcing](#event-sourcing), [Event Stream](#event-stream)

### Event Stream

A chronological sequence of events belonging to a specific aggregate instance. Each aggregate instance has its own event stream, identified by a combination of the stream category and the aggregate's identity. Event streams are the fundamental unit of storage in event sourcing.

[Learn more →](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md) | **See also**: [Event Store](#event-store), [Stream Category](#stream-category)

### Fact Event

A domain event that encloses the *entire* state of an aggregate at a specific point in time. Protean generates fact events automatically when `fact_events=True` is set on an aggregate. They enable the Event-Carried State Transfer pattern by giving consumers a complete, self-contained snapshot of the aggregate.

[Learn more →](https://docs.proteanhq.com/dev/concepts/building-blocks/events/#fact-events) | **See also**: [Delta Event](#delta-event), [Event-Carried State Transfer](#event-carried-state-transfer)

### Hydration

The process of reconstructing an aggregate's current state from its persisted representation. In event-sourced systems, hydration means replaying all events in the aggregate's stream. In traditional CQRS, it means loading the aggregate's current-state record from the persistence store.

[Learn more →](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md) | **See also**: [Event Sourcing](#event-sourcing), [Replay](#replay), [Snapshot](#snapshot)

### Replay

The process of reprocessing a sequence of historical events to reconstruct an aggregate's state or to rebuild a projection from scratch. Replay is a core capability of event-sourced systems, enabling debugging, auditing, and the creation of new read models from existing event history.

[Learn more →](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md) | **See also**: [Event Sourcing](#event-sourcing), [Hydration](#hydration), [Projection](#projection)

### Snapshot

A saved point-in-time representation of an aggregate's state, used to optimize hydration performance in event-sourced systems. Instead of replaying the entire event history, the system loads the most recent snapshot and only replays events that occurred after it. Protean's snapshot threshold is configurable (default: 10 events).

[Learn more →](https://docs.proteanhq.com/dev/reference/configuration/index.md) | **See also**: [Event Sourcing](#event-sourcing), [Hydration](#hydration)

### `@apply` Decorator

A decorator used on methods within event-sourced aggregates to mutate aggregate state in response to a specific event type. When an event is raised or replayed, Protean calls the matching `@apply` method to update the aggregate's attributes. This separates event raising (business intent) from state mutation (mechanical update).

[Learn more →](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md) | **See also**: [Event Sourcing](#event-sourcing), [Aggregate](#aggregate), [Domain Event](#domain-event)

### `event_sourced` Option

A class keyword (`class Account(Aggregate, event_sourced=True)`) that switches the aggregate's persistence model from current-state storage to event sourcing. When enabled, the aggregate's state is derived entirely from replaying its event stream rather than loading a snapshot from a database table. The old `is_event_sourced` spelling was removed in v0.19.0 and raises `ConfigurationError`.

[Learn more →](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md) | **See also**: [Event Sourcing](#event-sourcing), [`@apply` Decorator](#apply-decorator)

______________________________________________________________________

## Domain Elements

### Command

An immutable message expressing the intent to perform a specific action or change the system's state. Commands are named using imperative verbs (e.g., `PlaceOrder`, `CancelReservation`) and carry the data needed to perform the requested action. In Protean, commands are declared as a subclass of `Command`.

[Learn more →](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md) | **See also**: [Command Handler](#command-handler), [Domain Event](#domain-event)

### Command Handler

A component responsible for processing a command by executing the corresponding business logic on an aggregate. Each command handler is connected to a single aggregate and orchestrates the state change in response to a command. In Protean, command handlers are declared as a subclass of `CommandHandler`.

[Learn more →](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md) | **See also**: [Command](#command), [Aggregate](#aggregate)

### Domain Event

An immutable record of something significant that happened in the domain. Events are named in past tense (e.g., `OrderPlaced`, `PaymentProcessed`) and capture the relevant data about the state change. Domain events are the primary mechanism for communication between aggregates and bounded contexts. In Protean, events are declared as a subclass of `Event`.

[Learn more →](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md) | **See also**: [Event Handler](#event-handler), [Fact Event](#fact-event), [Delta Event](#delta-event)

### Domain Service

A stateless component that encapsulates domain logic which does not naturally belong to any single aggregate, entity, or value object. Domain services typically coordinate operations that span multiple aggregates or implement complex business rules. In Protean, domain services are declared as a subclass of `DomainService`.

[Learn more →](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md) | **See also**: [Aggregate](#aggregate), [Application Service](#application-service)

### Event Handler

A component that reacts to domain events by executing follow-up business logic. Event handlers enable decoupled, reactive behavior. They listen for specific events and perform actions such as updating other aggregates, sending notifications, or triggering external processes. In Protean, event handlers are declared as a subclass of `EventHandler`.

[Learn more →](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md) | **See also**: [Domain Event](#domain-event), [Subscriber](#subscriber)

### Invariant

A business rule or constraint that must always hold true within a domain concept. Invariants are checked before and after every state change to ensure the aggregate remains in a valid state. In Protean, invariants are defined as methods decorated with `@invariant` within an aggregate or entity class.

[Learn more →](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md) | **See also**: [Aggregate](#aggregate), [Validation](#validation)

### Process Manager

A stateful, event-driven coordinator that manages multi-step business processes spanning multiple aggregates. Process managers correlate events from different streams to the same running instance, maintain their own event-sourced state, and issue commands to drive other aggregates forward. They have a defined lifecycle, starting with an initiating event and completing when the process reaches a terminal state. In Protean, process managers are declared as a subclass of `ProcessManager`.

[Learn more →](https://docs.proteanhq.com/dev/guides/consume-state/process-managers/index.md) | **See also**: [Event Handler](#event-handler), [Command](#command), [Domain Event](#domain-event)

### Projection

A read-optimized, denormalized view of data constructed by processing one or more event streams. Projections are the primary mechanism for building read models in CQRS, tailored to specific query needs. In Protean, projections are declared as a subclass of `Projection`.

[Learn more →](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md) | **See also**: [Projector](#projector), [Read Model](#read-model)

### Subscriber

A component that consumes messages from external message brokers or other systems outside the domain boundary. Subscribers bridge the gap between external messaging infrastructure and the domain's internal event handling. In Protean, subscribers are declared as a subclass of `Subscriber`.

[Learn more →](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md) | **See also**: [Broker](#broker), [Event Handler](#event-handler)

______________________________________________________________________

## Fields & Data

### Association Field

A field type that defines a relationship between domain elements. An aggregate declares one with a type annotation: `list[Child]` for a one-to-many relationship and `Child | None` for a one-to-one relationship. Protean adds the inverse relationship, from a child entity back to its parent aggregate.

[Learn more →](https://docs.proteanhq.com/dev/reference/fields/association-fields/index.md) | **See also**: [Field](#field), [Shadow Field](#shadow-field)

### Container Field

A field type that holds multiple or composite values. You annotate a field with `list[T]` for an ordered collection, `set[T]` for unique items, `dict[str, T]` for a key-value mapping, or a value object class to embed a value object directly within an entity or aggregate.

[Learn more →](https://docs.proteanhq.com/dev/reference/fields/container-fields/index.md) | **See also**: [Field](#field), [Value Object](#value-object)

### Field

The fundamental building block for defining the structure and data types of domain elements. Fields handle type validation, constraints, and defaults. Protean provides simple fields (`str`, `int`, `float`, `bool`, `datetime.date`, `datetime.datetime`, etc.), container fields, and association fields.

[Learn more →](https://docs.proteanhq.com/dev/reference/fields/index.md) | **See also**: [Simple Field](#simple-field), [Container Field](#container-field), [Association Field](#association-field)

### Identity

A unique identifier that distinguishes one entity or aggregate instance from all others. In Protean, identity can be configured through identity strategies (`uuid`, `function`), identity types (`string`, `integer`, `uuid`), and custom identifier fields.

[Learn more →](https://docs.proteanhq.com/dev/reference/domain-elements/identity/index.md) | **See also**: [Entity](#entity), [Aggregate](#aggregate)

### Shadow Field

A field that Protean adds to store the identifier (the foreign key) of a child entity's parent, such as `order_id` for the `order` of a child entity. `via` on the parent's field gives the link another name. Each inner field of an embedded value object also has a shadow field, which names its column.

[Learn more →](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md) | **See also**: [Association Field](#association-field), [Identity](#identity)

### Simple Field

A basic field type for scalar data values. You annotate one with a type such as `str`, `int`, `float`, `bool`, `datetime.date` or `datetime.datetime`. `auto(identifier=True)` declares an identity that Protean generates, and `field(identifier=True)` declares an identity that you supply.

[Learn more →](https://docs.proteanhq.com/dev/reference/fields/simple-fields/index.md) | **See also**: [Field](#field), [Identity](#identity)

### Validation

The process of ensuring data conforms to defined constraints and business rules. Protean supports field-level validation (type checks, required fields, max length, allowed values) and domain-level validation through invariants. Custom validators can be attached to individual fields for domain-specific constraints.

[Learn more →](https://docs.proteanhq.com/dev/guides/domain-behavior/validations/index.md) | **See also**: [Field](#field), [Invariant](#invariant)

______________________________________________________________________

## Application Layer

### Application Service

A service that orchestrates a specific business use case by coordinating between the domain model and infrastructure. Application services receive commands, load aggregates from repositories, invoke domain logic, and persist the results. In Protean, application services are declared as a subclass of `ApplicationService`.

[Learn more →](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md) | **See also**: [Command Handler](#command-handler), [Domain Service](#domain-service), [Repository](#repository)

### `@use_case` Decorator

A decorator applied to methods within an application service to mark them as use case entry points. It automatically wraps the method body in a `UnitOfWork` context, providing transaction management: if the method succeeds, all changes are committed; if it raises, all changes are rolled back. If the method runs while a Unit of Work of the same domain is already active (for example when called from a command handler), it joins that transaction rather than opening its own.

[Learn more →](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md) | **See also**: [Application Service](#application-service), [Unit of Work](#unit-of-work)

### Composition

The process of assembling a domain by registering its elements (aggregates, entities, value objects, commands, events, handlers, and services) into the `Domain` registry. In Protean, `domain.init()` registers each element class in the domain's folder, `register()` adds a class declared elsewhere, and initialization wires them together.

[Learn more →](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md) | **See also**: [Domain](#domain)

### Custom Repository

A repository with user-defined methods that go beyond standard CRUD operations, tailored to specific aggregate access patterns. Custom repositories allow encapsulating complex queries and domain-specific data access logic while maintaining the abstraction boundary. In Protean, custom repositories are declared as a subclass of `Repository`.

[Learn more →](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md) | **See also**: [Repository](#repository), [Data Access Object (DAO)](#data-access-object-dao)

### Database Model

A persistence-technology-specific data schema that maps domain elements to their storage representation. Database models translate between domain objects and the underlying storage format (relational tables, document structures, etc.). In Protean, database models are declared as a subclass of `DatabaseModel`.

[Learn more →](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md) | **See also**: [Repository](#repository), [Provider](#provider), [Schema](#schema)

### Projector

A specialized handler responsible for keeping projections up to date by listening to domain events and applying the corresponding changes to projection data. Projectors work exclusively with projections, translating domain events into read model updates. In Protean, projectors are declared as a subclass of `Projector`.

[Learn more →](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md) | **See also**: [Projection](#projection), [Event Handler](#event-handler)

### Repository

An abstraction that encapsulates the storage, retrieval, and search behavior for aggregates. Repositories provide a collection-like interface that isolates domain logic from the details of data storage, so the persistence mechanism can be swapped without affecting the domain model.

[Learn more →](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md) | **See also**: [Aggregate](#aggregate), [Custom Repository](#custom-repository), [Unit of Work](#unit-of-work)

### Schema

The word has three meanings in Protean:

- **Database schema**: The tables and indexes that a provider with the `SCHEMA_MANAGEMENT` capability stores data in, where `schema_name` on a database model names the table, [`protean db setup` and `protean db drop`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md) create and remove them, and, on a relational database, [migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md) change them.
- **Element schema**: The JSON Schema, Avro or Protobuf description of one element's fields, which [`protean schema generate`](https://docs.proteanhq.com/dev/reference/cli/schema/index.md) writes and which [changes as events evolve](https://docs.proteanhq.com/dev/guides/evolving-events/index.md).
- **IR schema**: The [structure of the IR document](https://docs.proteanhq.com/dev/reference/ir-specification/index.md) itself, which the document names in its `$schema` key and whose version, `SCHEMA_VERSION` in the code, it carries in `ir_version`.

**See also**: [Database Model](#database-model), [Intermediate Representation (IR)](#intermediate-representation-ir)

### Unit of Work

A pattern that groups all changes made to aggregates within a single business operation into an atomic transaction. The unit of work tracks changes, coordinates persistence, and ensures that either all changes are committed or none are. In Protean, the unit of work is managed automatically via a context manager.

[Learn more →](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md) | **See also**: [Repository](#repository), [Transaction Boundary](#transaction-boundary)

______________________________________________________________________

## Reactive Layer

### Event-Driven Architecture

An architectural style in which the flow of the program is determined by events. Significant state changes that are published and consumed asynchronously. Components communicate by producing and reacting to events rather than through direct calls, promoting loose coupling and scalability. Protean's reactive layer is built on this principle.

[Learn more →](https://docs.proteanhq.com/dev/guides/consume-state/index.md) | **See also**: [Domain Event](#domain-event), [Event Handler](#event-handler), [Eventual Consistency](#eventual-consistency)

### Stream Category

A logical name that groups related message streams together. Stream categories serve as the routing mechanism for subscriptions, determining which handlers receive which messages. In Protean, stream categories are derived from the aggregate class name by default and can be customized via the `stream_category` meta option.

[Learn more →](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md) | **See also**: [Event Stream](#event-stream), [Subscription](#subscription)

______________________________________________________________________

## Infrastructure

### Adapter

A concrete implementation of a port that connects the domain to a specific technology. Adapters translate between the domain's abstract interfaces and the details of external systems (databases, message brokers, caches). Protean ships with adapters for PostgreSQL, Elasticsearch, Redis, Message DB, and more.

[Learn more →](https://docs.proteanhq.com/dev/concepts/ports-and-adapters/index.md) | **See also**: [Port](#port), [Ports and Adapters Architecture](#ports-and-adapters-architecture)

### Broker

A message broker infrastructure component responsible for publishing and delivering messages (events and commands) between producers and consumers. Protean supports multiple broker implementations including an inline (in-process) broker for development and Redis-based brokers for production.

[Learn more →](https://docs.proteanhq.com/dev/reference/adapters/broker/index.md) | **See also**: [Adapter](#adapter), [Subscriber](#subscriber)

### Cache

A caching infrastructure component for storing frequently accessed data to reduce load on primary data stores and improve response times. In Protean, caches are configured as adapters and can be backed by implementations such as Redis.

[Learn more →](https://docs.proteanhq.com/dev/reference/adapters/cache/index.md) | **See also**: [Adapter](#adapter), [Provider](#provider)

### Data Access Object (DAO)

A pattern that provides a low-level abstract interface for database operations. In Protean, repositories call the DAO layer, and the DAO layer calls the persistence technologies directly, so repositories can stay technology-agnostic.

[Learn more →](https://docs.proteanhq.com/dev/reference/adapters/database/index.md) | **See also**: [Repository](#repository), [Provider](#provider)

### Event Store Adapter

An adapter implementation for persisting and retrieving domain events. Event store adapters provide the concrete storage mechanism for event sourcing, supporting operations like appending events, reading streams, and managing snapshots. Protean includes a Message DB adapter for production use.

[Learn more →](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md) | **See also**: [Event Store](#event-store), [Adapter](#adapter)

### Outbox Pattern

A reliability pattern for publishing messages to a broker. Protean writes events to an outbox table in the same database transaction as the aggregate changes. After the transaction commits, a background processor reads the events and publishes them to the broker at least once.

[Learn more →](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md) | **See also**: [Broker](#broker), [Transaction Boundary](#transaction-boundary), [Unit of Work](#unit-of-work)

### Port

An abstract interface that defines the contract between the domain and external infrastructure. Ports specify *what* capabilities are needed (persistence, messaging, caching) without prescribing *how* they are implemented. In Protean, ports include `DatabasePort`, `BrokerPort`, `EventStorePort`, and `CachePort`.

[Learn more →](https://docs.proteanhq.com/dev/concepts/ports-and-adapters/index.md) | **See also**: [Adapter](#adapter), [Ports and Adapters Architecture](#ports-and-adapters-architecture)

### Ports and Adapters Architecture

An architectural pattern (also known as Hexagonal Architecture) that isolates the domain model from technology concerns. The domain defines ports (abstract interfaces) for its infrastructure needs, and adapters provide concrete implementations. This separation allows swapping technologies without changing domain logic.

[Learn more →](https://docs.proteanhq.com/dev/concepts/ports-and-adapters/index.md) | **See also**: [Adapter](#adapter), [Port](#port)

### Provider

The adapter that backs a port, such as a database, broker, event store or cache. Each configuration section picks its adapter with the `provider` key, for example `provider = "postgresql"` under `[databases.default]`. An aggregate picks one of the configured databases with its `database` option, so different aggregates can use different databases.

[Learn more →](https://docs.proteanhq.com/dev/reference/configuration/index.md) | **See also**: [Adapter](#adapter), [Database Model](#database-model)

### Structured Logging

Protean's built-in logging system based on structlog. `configure_logging()` sets up environment-aware structured logging with JSON output in production and colored console output in development. Supports context variables that propagate across async boundaries, method call tracing, rotating file handlers, and automatic suppression of noisy third-party loggers.

[Learn more →](https://docs.proteanhq.com/dev/guides/server/index.md) | **See also**: [Engine](#engine), [Observatory](#observatory)

______________________________________________________________________

## Integrations

### DomainContextMiddleware

An ASGI middleware for FastAPI applications that automatically pushes the correct Protean domain context per HTTP request. Maps URL path prefixes to `Domain` instances using longest-prefix-first matching. Requests that don't match any prefix pass through without a domain context. Supports both static route-to-domain maps and custom resolver callables.

[Learn more →](https://docs.proteanhq.com/dev/guides/fastapi/index.md) | **See also**: [Domain](#domain), [Bounded Context](#bounded-context)

### Exception Handlers (FastAPI)

A set of pre-built exception handlers (`register_exception_handlers`) that map Protean domain exceptions to standard HTTP responses. `ValidationError` and `InvalidDataError` become 400, `ObjectNotFoundError` becomes 404, `InvalidStateError` becomes 409, and `InvalidOperationError` becomes 422.

[Learn more →](https://docs.proteanhq.com/dev/guides/fastapi/#exception-handlers) | **See also**: [DomainContextMiddleware](#domaincontextmiddleware)

______________________________________________________________________

## Server & Messaging

### Consumer Group

A mechanism that allows multiple instances of an application to process messages from the same stream in parallel. Each message goes to one consumer in the group at a time. If a consumer crashes before it acknowledges a message, the message is delivered again, so a handler can receive it more than once. Consumer groups provide automatic load balancing and fault tolerance. In Protean, consumer groups are used by `StreamSubscription` via Redis Streams.

[Learn more →](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md) | **See also**: [Subscription](#subscription), [Engine](#engine)

### Dead Letter Queue

A dedicated stream for failed messages: Protean moves a message there after the message exhausts all retry attempts. Dead letter queues preserve failed messages along with error metadata, enabling debugging, analysis, and manual reprocessing.

[Learn more →](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md) | **See also**: [Subscription](#subscription), [Idempotency](#idempotency)

### CommandDispatcher

An internal routing mechanism that consolidates multiple command handler subscriptions on the same stream category into a single subscription. The engine creates one `CommandDispatcher` per stream category instead of N separate subscriptions that compete for the same messages. The dispatcher reads each command once and routes it to the correct handler based on the command type.

[Learn more →](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md) | **See also**: [Command Handler](#command-handler), [Engine](#engine), [Subscription](#subscription)

### Engine

The core async message processing system in Protean that manages the lifecycle of subscriptions, coordinates message handling, and provides graceful startup and shutdown. The engine polls for messages from event stores and brokers, delivers them to the appropriate handlers, and tracks processing state.

[Learn more →](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md) | **See also**: [Subscription](#subscription), [Broker](#broker)

### Idempotency

The property ensuring that processing the same message multiple times produces the same result as processing it once. Idempotent handlers are essential in distributed systems where messages may be delivered more than once due to retries, network issues, or at-least-once delivery guarantees.

[Learn more →](https://docs.proteanhq.com/dev/reference/guarantees/#exactly-once-effect) | **See also**: [Command Handler](#command-handler), [Event Handler](#event-handler)

### Message

A piece of data transmitted between components in an event-driven system. In Protean, messages are the supertype encompassing both commands (requests to do something) and domain events (records of something that happened). Messages flow through streams and are processed by handlers.

[Learn more →](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md) | **See also**: [Command](#command), [Domain Event](#domain-event), [Stream Category](#stream-category)

### MessageTrace

A structured dataclass that records one stage of a message's processing in the pipeline. Each trace captures the event type, domain, stream, message identity, status, handler name, processing duration, and optional error and metadata. MessageTrace events are serialized to JSON and published to Redis Pub/Sub by the TraceEmitter.

[Learn more →](https://docs.proteanhq.com/dev/reference/server/observability/index.md) | **See also**: [TraceEmitter](#traceemitter), [Observatory](#observatory)

### Observatory

A standalone FastAPI server (`Observatory`) that provides real-time monitoring of the Protean message processing pipeline. It subscribes to the trace event channel and exposes an HTML dashboard, Server-Sent Events stream, REST API for infrastructure health and statistics, and a Prometheus metrics endpoint. Runs on its own port (default 9000), separate from the application.

[Learn more →](https://docs.proteanhq.com/dev/reference/server/observability/index.md) | **See also**: [TraceEmitter](#traceemitter), [MessageTrace](#messagetrace), [Engine](#engine)

### Position Tracking

The mechanism by which subscriptions track which messages have been successfully processed. Position tracking ensures that after a restart, a subscription resumes from where it left off rather than reprocessing the entire stream. Different subscription types implement position tracking differently (cursor-based, consumer group ACKs, etc.).

[Learn more →](https://docs.proteanhq.com/dev/concepts/async-processing/subscriptions/index.md) | **See also**: [Subscription](#subscription), [Consumer Group](#consumer-group)

### Subscription

A long-running process that connects message sources (event stores or brokers) to handlers. Subscriptions manage the message flow lifecycle: polling for new messages, delivering them to handlers, tracking processed positions, and handling errors with retries. Protean provides `StreamSubscription`, `EventStoreSubscription`, and `BrokerSubscription` types.

[Learn more →](https://docs.proteanhq.com/dev/concepts/async-processing/subscriptions/index.md) | **See also**: [Engine](#engine), [Stream Category](#stream-category), [Position Tracking](#position-tracking)

### TraceEmitter

A lightweight component attached to the Engine that publishes structured `MessageTrace` events to Redis Pub/Sub as messages flow through the processing pipeline. The TraceEmitter is designed to add zero overhead when no client subscribes to the trace channel. It checks subscriber count via `PUBSUB NUMSUB` and short-circuits before any serialization when no subscribers are found. Tracing failures are silently swallowed and never affect message processing.

[Learn more →](https://docs.proteanhq.com/dev/reference/server/observability/index.md) | **See also**: [MessageTrace](#messagetrace), [Observatory](#observatory), [Engine](#engine)

### Transaction Boundary

The scope within which all state changes must be atomic, either all succeed or all are rolled back. In domain-driven design, each aggregate defines a transaction boundary. No single transaction should span multiple aggregates; cross-aggregate consistency is achieved through eventual consistency via domain events.

[Learn more →](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md) | **See also**: [Aggregate](#aggregate), [Unit of Work](#unit-of-work), [Eventual Consistency](#eventual-consistency)

______________________________________________________________________

## Testing

### DomainFixture

A test lifecycle manager provided by `protean.integrations.pytest` that initializes the domain, sets up and tears down the database schema, and cleans up per-test data across all adapters. `DomainFixture` is the recommended way to set up Protean's test infrastructure in pytest, providing `setup()`, `teardown()`, and `domain_context()` methods.

[Learn more →](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/index.md) | **See also**: [Domain Model Testing](#domain-model-testing), [Test Mode](#test-mode)

### Domain Model Testing

The practice of testing domain logic in isolation from infrastructure, using plain Python objects without mocks. Because Protean's domain model is technology-agnostic, aggregates, entities, value objects, and domain services can be tested directly by constructing them, invoking their methods, and asserting on their state.

[Learn more →](https://docs.proteanhq.com/dev/guides/testing/domain-model-tests/index.md) | **See also**: [Domain Model](#domain-model), [Test Mode](#test-mode)

### Test Mode

A setting of the Protean engine for automated tests. In test mode, the engine processes the waiting messages and stops when it has no work left or reaches its [time limit](https://docs.proteanhq.com/dev/reference/cli/runtime/server/#test-mode). It retries a failing handler by the same rules as in a normal run.

[Learn more →](https://docs.proteanhq.com/dev/guides/testing/index.md) | **See also**: [Engine](#engine), [Domain Model Testing](#domain-model-testing)
