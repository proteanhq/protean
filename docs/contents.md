# Contents

A complete listing of every page in the Protean documentation. Use your
browser's search (`Ctrl+F` / `Cmd+F`) to find any topic.

---

## Getting Started

- [Installation](./guides/getting-started/installation.md): Set up Python and install Protean.
- [Hello, Protean!](./guides/getting-started/hello.md): Define, save, and load your first aggregate in under 20 lines.
- [Quickstart](./guides/getting-started/quickstart.md): Build a domain in 5 minutes with in-memory adapters.

### Tutorial: Building Bookshelf

A guided, hands-on tutorial building a complete online bookstore.

- [Tutorial: Building Bookshelf](./guides/getting-started/tutorial/index.md): What the Bookshelf tutorial builds and how its five parts are organized.

**Part I: Building the Domain**

- [1. Your First Aggregate](./guides/getting-started/tutorial/01-your-first-aggregate.md): Create the foundation with a working Book aggregate.
- [2. Rich Fields and Value Objects](./guides/getting-started/tutorial/02-fields-and-value-objects.md): Add rich field types and create Money and Address value objects.
- [3. Entities and Associations](./guides/getting-started/tutorial/03-entities-and-associations.md): Build the Order aggregate with child entities.
- [4. Business Rules](./guides/getting-started/tutorial/04-business-rules.md): Add invariants and encapsulate behavior in aggregate methods.

**Part II: Making It Real**

- [5. Commands and Handlers](./guides/getting-started/tutorial/05-commands.md): Formalize state changes with commands and command handlers.
- [6. Events and Reactions](./guides/getting-started/tutorial/06-events-and-reactions.md): Define events, raise them from aggregates, and react with handlers.
- [7. Projections](./guides/getting-started/tutorial/07-projections.md): Build read-optimized views from events.
- [8. Connecting a Real Database](./guides/getting-started/tutorial/08-persistence.md): Switch to PostgreSQL with a configuration change.
- [9. Structuring the Project](./guides/getting-started/tutorial/09-project-structure.md): Organize domain code into a proper project layout with auto-discovery.
- [10. Exposing the Domain Through an API](./guides/getting-started/tutorial/10-api.md): Build a FastAPI web layer for commands and projections.
- [11. Testing Your Domain](./guides/getting-started/tutorial/11-testing.md): Testing strategies for every layer of the application.

**Part III: Growing the System**

- [12. Going Async with the
  Server](./guides/getting-started/tutorial/12-going-async.md): Move side
  effects to background processing with the Protean server.
- [13. Domain Services](./guides/getting-started/tutorial/13-domain-services.md): Cross-aggregate business logic with domain services.
- [14. Subscribers](./guides/getting-started/tutorial/14-subscribers.md): Consume messages from external systems.
- [15. Fact Events](./guides/getting-started/tutorial/15-fact-events.md): Auto-generated snapshots for reporting pipelines.

**Part IV: Production Operations**

- [16. Message Tracing](./guides/getting-started/tutorial/16-message-tracing.md): Track commands and events with correlation and causation IDs.
- [17. Dead Letter Queues](./guides/getting-started/tutorial/17-dead-letter-queues.md): Inspect, replay, and purge failed messages.
- [18. Monitoring Subscription Health](./guides/getting-started/tutorial/18-monitoring.md): Monitor subscription health with the Observatory dashboard.
- [19. Priority Lanes](./guides/getting-started/tutorial/19-priority-lanes.md): Bulk imports without starving production traffic.

**Part V: System Mastery**

- [20. Process Managers](./guides/getting-started/tutorial/20-process-managers.md): Orchestrate multi-step workflows with compensation.
- [21. Advanced Query Patterns](./guides/getting-started/tutorial/21-query-patterns.md): Filtering, sorting, pagination, and cross-aggregate projections.
- [22. The Full Picture](./guides/getting-started/tutorial/22-full-picture.md): Complete architecture reference and where to go next.

### Tutorial: Building Fidelis

A guided, hands-on tutorial building an event-sourced digital banking ledger.

- [Tutorial: Building Fidelis](./guides/getting-started/es-tutorial/index.md): What the Fidelis tutorial builds and how its five parts are organized.

**Part I: Building the Foundation**

- [1. The Faithful Ledger](./guides/getting-started/es-tutorial/01-the-faithful-ledger.md): Create an event-sourced Account aggregate that records every state change as an event.
- [2. Deposits and Withdrawals](./guides/getting-started/es-tutorial/02-deposits-and-withdrawals.md): Add several event types to one aggregate and apply each to its state.
- [3. Commands and the Pipeline](./guides/getting-started/es-tutorial/03-commands-and-pipeline.md): Give external callers a contract with commands and command handlers.
- [4. Business Rules](./guides/getting-started/es-tutorial/04-business-rules.md): Add invariants that are checked after every state change.
- [5. Testing the Ledger](./guides/getting-started/es-tutorial/05-testing-the-ledger.md): Test the aggregate with the `given()` testing DSL.

**Part II: Growing the Platform**

- [6. The Account Dashboard](./guides/getting-started/es-tutorial/06-account-dashboard.md): Build a read-optimized projection and a projector that keeps it current.
- [7. Reacting to Events](./guides/getting-started/es-tutorial/07-reacting-to-events.md): Trigger side effects with event handlers.
- [8. Going Async](./guides/getting-started/es-tutorial/08-going-async.md): Configure Redis, the outbox, and the server for asynchronous event processing.
- [9. Transferring Funds](./guides/getting-started/es-tutorial/09-transferring-funds.md): Coordinate a transfer across two accounts with a process manager.
- [10. Entities Inside Aggregates](./guides/getting-started/es-tutorial/10-entities-inside-aggregates.md): Add a child entity to an event-sourced aggregate.

**Part III: Evolution and Adaptation**

- [11. Event Upcasting](./guides/getting-started/es-tutorial/11-event-upcasting.md): Add a field to an event and transform old events when they are read.
- [12. Snapshots](./guides/getting-started/es-tutorial/12-snapshots.md): Load high-volume aggregates from a snapshot plus the events after it.
- [13. Temporal Queries](./guides/getting-started/es-tutorial/13-temporal-queries.md): Reconstruct an aggregate at a past version or point in time.
- [14. External Integrations](./guides/getting-started/es-tutorial/14-connecting-outside-world.md): Consume external messages with a subscriber and add metadata with enrichers.

**Part IV: Production Operations**

- [15. Fact Events](./guides/getting-started/es-tutorial/15-fact-events.md): Emit the complete current state of an aggregate on every change.
- [16. Message Tracing](./guides/getting-started/es-tutorial/16-message-tracing.md): Follow the causal chain of a command through correlation and causation IDs.
- [17. Dead Letter Queues](./guides/getting-started/es-tutorial/17-dead-letter-queues.md): Find, diagnose, and replay messages that failed after retries.
- [18. Monitoring Subscription Health](./guides/getting-started/es-tutorial/18-monitoring-health.md): Watch subscription lag and failures before users report them.
- [19. Priority Lanes](./guides/getting-started/es-tutorial/19-priority-lanes.md): Run a bulk migration without starving production traffic.

**Part V: Mastery**

- [20. Rebuilding Projections](./guides/getting-started/es-tutorial/20-rebuilding-projections.md): Truncate a projection and rebuild it by replaying events.
- [21. The Event Store as a Database](./guides/getting-started/es-tutorial/21-event-store-database.md): Read, search, and count events directly in the event store.
- [22. The Full Picture](./guides/getting-started/es-tutorial/22-the-full-picture.md): Review the full architecture, a multi-aggregate projection, and the production configuration.

---

## Guides

Comprehensive reference organized by topic. Each guide covers one area
in detail.

- [Guide Overview](./guides/index.md): How the guides are organized and where to start.
- [How Do I...?](./how-do-i.md): Task-oriented index: find the right guide by what you're trying to do.

### Choose a Path

- [Architectural Pathways](./guides/pathways/index.md): Three approaches that share one domain model and differ in how requests reach an aggregate and how it stores its state.
- [DDD Pathway](./guides/pathways/ddd.md): Aggregates, application services, and repositories.
- [CQRS Pathway](./guides/pathways/cqrs.md): Separate reads from writes with commands and projections.
- [Event Sourcing Pathway](./guides/pathways/event-sourcing.md): Derive state from event replay.
- [Migrating Between Architectures](./guides/pathways/migrating-between-architectures.md): Code changes to add commands to a domain that uses application services, and to event-source an aggregate.

### Set Up the Domain

- [The Domain Object](./guides/compose-a-domain/index.md): The composition root that registers elements, holds configuration, and connects adapters.
- [Register Elements](./guides/compose-a-domain/register-elements.md): How elements register themselves with the domain.
- [Initialize the Domain](./guides/compose-a-domain/initialize-domain.md): Call `init()` to wire everything together.
- [Activate the Domain](./guides/compose-a-domain/activate-domain.md): Bind the domain to a context for use.
- [When to Compose](./guides/compose-a-domain/when-to-compose.md): Lifecycle and timing of domain composition.
- [Configure for Production](./guides/compose-a-domain/production-configuration.md): Environment overlays, env var substitution, adapter selection.
- [Run Schema Migrations](./guides/compose-a-domain/schema-migrations.md): Change tables with migrations from the dev box, through CI, to production.
- [Choosing Adapters](./guides/compose-a-domain/choosing-adapters.md): Pick the right database, broker, event store, and cache for each workload.
- [Inspecting the IR](./guides/compose-a-domain/inspecting-the-ir.md): Generate and explore the domain's Intermediate Representation.
- [Schema Generation](./guides/compose-a-domain/schema-generation.md): Generate JSON Schema files for domain elements.
- [Domain Elements Reference](./reference/domain-elements/index.md): Element bases, the object model, and identity configuration.
- [Domain Constructor](./reference/domain-elements/domain-constructor.md): `Domain()` parameters: root_path, name, config, identity_function.
- [Element Bases](./reference/domain-elements/element-bases.md): The base class of each element kind and its class keywords.
- [Object Model](./reference/domain-elements/object-model.md): Common structure and traits shared by all domain elements.

### Define Domain Elements

- [Defining Concepts](./guides/domain-definition/index.md): Foundational domain concepts using DDD tactical patterns.
- [Aggregates](./guides/domain-definition/aggregates.md): Model domain concepts with unique identity.
- [Entities](./guides/domain-definition/entities.md): Objects with identity that compose aggregates.
- [Value Objects](./guides/domain-definition/value-objects.md): Immutable descriptive objects identified by their attributes.
- [Fields](./guides/domain-definition/fields.md): Declare attributes on domain elements: types, required flags, defaults, constraints, validators.
- [Declaring Indexes](./guides/domain-definition/indexes.md): Declare composite, unique, partial, and covering indexes on aggregates and entities.
- [Identity](./guides/domain-definition/identity.md): Configure identity generation: UUIDs, integers, user-supplied keys, or a custom function.
- [Expressing Relationships](./guides/domain-definition/relationships.md): Model associations between domain elements.
- [Events](./guides/domain-definition/events.md): Model past changes as discrete, meaningful facts.
- [Choosing Element Types](./concepts/building-blocks/choosing-element-types.md): Checklists and decision flows for choosing element types.

**Field & Identity Reference**

- [Fields Overview](./reference/fields/index.md): Field types, attributes, options, and functionalities.
- [Defining Fields](./reference/fields/defining-fields.md): Three styles for declaring fields, and the legal field types.
- [Simple Fields](./reference/fields/simple-fields.md): String, Text, Integer, Float, Boolean, and other primitives.
- [Container Fields](./reference/fields/container-fields.md): Fields that hold and embed value objects.
- [Association Fields](./reference/fields/association-fields.md): HasOne, HasMany, and Reference fields for relationships.
- [Common Arguments](./reference/fields/arguments.md): Shared field arguments like `required`, `default`, and `description`.
- [Custom Fields](./reference/fields/custom-fields.md): Build a field over a Python type that has no built-in factory.
- [Identity Reference](./reference/domain-elements/identity.md): Identity strategies, types, generated values and errors.
- [Indexes Reference](./reference/domain-elements/indexes.md): The `Index` API, options, dialect support matrix, and `Index.from_sql` escape hatch.

### Add Rules and Behavior

- [Domain Behavior](./guides/domain-behavior/index.md): Enforcing business rules through validations, invariants, and methods.
- [Validations](./guides/domain-behavior/validations.md): Field-level validation using types, options, and custom validators.
- [Invariants](./guides/domain-behavior/invariants.md): Business rules that must always hold true within an aggregate.
- [Mutating Aggregates](./guides/domain-behavior/aggregate-mutation.md): Modify state through named methods reflecting actions and events.
- [Status Transitions](./guides/domain-behavior/status-transitions.md): Enforce lifecycle state machines with the Status field.
- [Raising Events](./guides/domain-behavior/raising-events.md): Notify other parts of the system through domain events.
- [Message Enrichment](./guides/domain-behavior/message-enrichment.md): Register hooks that add custom metadata to every event and command.
- [Correlation and Causation IDs](./guides/observability/correlation-and-causation.md): Track the causal chain of commands and events, traverse it programmatically, and follow the IDs across HTTP headers, OTEL spans, Observatory traces, structured logging, and cross-service boundaries.
- [Explore Your Domain in the Observatory](./guides/observability/exploring-your-domain.md): Use the Observatory's Domain Visualizer (topology, event flows, process managers) and Timeline (event browser, correlation chains, traces) to navigate a running domain.
- [Domain Services](./guides/domain-behavior/domain-services.md): Complex domain logic that spans multiple aggregates.
- [Error Handling](./guides/domain-behavior/error-handling.md): Raise, propagate, and handle domain exceptions.

### Change State

- [Changing State](./guides/change-state/index.md): Mechanisms for state changes: services, commands, and handlers.
- [Application Services](./guides/change-state/application-services.md): Bridge between the API layer and the domain model.
- [Commands](./guides/change-state/commands.md): Data transfer objects expressing intention to change state.
- [Command Handlers](./guides/change-state/command-handlers.md): Process commands and execute domain logic.
- [Repositories](./guides/change-state/repositories.md): Define custom repositories, the DAO layer, and database-specific persistence.
- [Persist Aggregates](./guides/change-state/persist-aggregates.md): Save aggregates using a repository's `add` method.
- [Retrieve Aggregates](./guides/change-state/retrieve-aggregates.md): QuerySets, filtering, Q objects, bulk operations, and result navigation.
- [Temporal Queries](./guides/change-state/temporal-queries.md): Reconstitute event-sourced aggregates at a specific version or point in time.
- [Unit of Work](./guides/change-state/unit-of-work.md): Automatic transaction management for aggregate changes.
- [Custom Database Models](./guides/change-state/database-models.md): Override auto-generated storage schemas with adapter-specific tuning.
- [Event Store Setup](./guides/change-state/event-store-setup.md): Choose, configure, and operate an event store.
- [Snapshots](./guides/change-state/snapshots.md): Optimize event-sourced aggregate loading with periodic checkpoints.

### React to Changes

- [Consuming State Changes](./guides/consume-state/index.md): React to state changes through handlers, projections, and subscribers.
- [Event Handlers](./guides/consume-state/event-handlers.md): Consume events to sync state or trigger side effects.
- [Process Managers](./guides/consume-state/process-managers.md): Coordinate multi-step processes across aggregates with stateful, event-sourced coordination.
- [Projections](./guides/consume-state/projections.md): Create read-optimized views built from events.
- [Projectors](./guides/consume-state/projectors.md): Define event handlers that maintain projections.
- [Query Handlers](./guides/consume-state/query-handlers.md): Process queries and return results from projections.
- [Subscribers](./guides/consume-state/subscribers.md): Consume messages from external brokers.
- [CloudEvents Interoperability](./guides/consume-state/cloudevents.md): Serialize events to CloudEvents v1.0 for external systems, and consume CloudEvents from external sources.
- [Stream Categories](./concepts/async-processing/stream-categories.md): How messages are organized and routed.
- [Event Upcasting](./guides/consume-state/event-upcasting.md): Transforming old event schemas to match the current version during replay.
- [Evolving Events Over Time](./guides/evolving-events.md): The full event-evolution workflow: add fields, rename with `renamed_from`, deprecate/supersede, upcast, and check compatibility.

### Run in Production

- [Configuration](./reference/configuration/index.md): Configure Protean through domain.toml and environment variables.
- [FastAPI Integration](./guides/fastapi/index.md): Domain context middleware, exception handlers, and best practices for using Protean with FastAPI.
- [HTTP wide events](./guides/fastapi/http-wide-events.md): One wide event per HTTP request via `DomainContextMiddleware`, correlation with domain-layer wide events, `[logging.http]` configuration.
- [Endpoint Tests](./guides/fastapi/testing-endpoints.md): Test that FastAPI endpoints dispatch the right command and return the right response.

**Observability**

- [Logging](./guides/server/logging.md): Configure structured logging, enrich wide events with business context, tail sampling, security events, disable auto-configuration.
- [Logging Reference](./reference/logging.md): Every `[logging]` key, every framework logger, every structured event and its fields.
- [Logging Concepts](./concepts/observability/logging.md): Wide events, query-oriented field design, the two-layer HTTP + domain split, tail sampling, high-cardinality backends, redaction as a pipeline stage.
- [Monitoring](./guides/server/monitoring.md): Use the Observatory for a dashboard, REST API, event stream, and Prometheus metrics.

**Server**

- [Server Overview](./concepts/async-processing/index.md): Asynchronous message processing engine for events, commands, and external messages.
- [Engine Architecture](./concepts/async-processing/engine.md): Core async processing, managing subscriptions and lifecycle.
- [Subscriptions](./concepts/async-processing/subscriptions.md): Connect handlers to message sources.
- [Server Reference](./reference/server/index.md): Configuration and operational reference for the async processing server.
- [Subscription Types](./reference/server/subscription-types.md): Stream and EventStore subscriptions for different use cases.
- [Subscription Configuration](./reference/server/configuration.md): Flexible configuration with priority hierarchy.
- [Outbox Pattern](./concepts/async-processing/outbox.md): Reliable message delivery via same-transaction storage.
- [Priority Lanes](./concepts/async-processing/priority-lanes.md): Keep bulk operations from delaying production events with a separate backfill lane.
- [Observability](./reference/server/observability.md): Real-time tracing, the Observatory monitoring server, SSE streaming, and Prometheus metrics.
- [OpenTelemetry Integration](./guides/server/opentelemetry.md): Distributed tracing, metrics, APM setup, and TraceParent propagation with OpenTelemetry.
- [Running the Server](./guides/server/index.md): Start, configure, and operate the Protean server.
- [Production Deployment](./guides/server/production-deployment.md): Process management, containers, scaling, and health checks for the server.
- [Harden the Server](./guides/server/hardening.md): Raise pool limits, enable K8s health probes, run DLQ maintenance, pick subscription profiles, emit OTEL metrics, and shut down gracefully.
- [Tuning Subscriptions](./guides/server/tuning-subscriptions.md): Pick a profile, override one setting, cap stream growth, use the circuit breaker, process events for one entity in order, and check consumer lag.
- [Using Priority Lanes](./guides/server/using-priority-lanes.md): Enable priority lanes and route workloads through the backfill lane.
- [Server Hardening Reference](./reference/server/hardening.md): Health endpoints, connection pools, circuit breaker, metrics, shutdown and optimistic locking settings, with links to the subscription and dead-letter queue options.
- [Sequential Processing by Partition Key](./reference/server/sequential-by.md): Process events that share a partition key one at a time, in publish order.
- [Multi-Worker Mode](./reference/server/supervisor.md): Run several Engine worker processes from one command with `--workers`.
- [Error Handling](./guides/server/error-handling.md): Retry logic, dead letter queues, and recovery mechanisms for message processing failures.
- [Dead Letter Queues](./guides/server/dead-letter-queues.md): Discover, inspect, replay, and purge messages that failed after retries were exhausted.
- [Using the Outbox](./guides/server/outbox.md): Reliably publish domain events via the outbox pattern; configuration, retries, cleanup.
- [Dispatching Published Events to External Brokers](./guides/server/external-event-dispatch.md): Configure external brokers to deliver published events to other bounded contexts.

**Scaling and Operations**

- [Multi-Domain Applications](./guides/multi-domain-applications.md): Structure an application with one `Domain` per bounded context.
- [Giving an Agent Domain Context](./guides/giving-agents-domain-context.md): Give a coding agent your domain through the MCP server or generated files.

**CLI**

- [CLI Overview](./reference/cli/index.md): The `protean` command-line interface for scaffolding and management.
- [`protean check`](./reference/cli/check.md): Validate a domain and report architecture fitness diagnostics as rich, JSON, SARIF, or GitHub annotations.
- [`protean upgrade`](./reference/cli/upgrade.md): Rewrite the old forms that it supports in place, or with `--check` list them and run a domain's upgrade-readiness checks.
- [CLI Conventions](./reference/cli/conventions.md): The result envelope and exit codes that commands follow.
- [`protean verify`](./reference/cli/verify.md): Run the init, check, and test stages in order and return one verdict.
- [Domain Discovery](./reference/cli/project/discovery.md): Use `--domain` to load and initialize domains.
- [`protean new`](./reference/cli/project/new.md): Initialize new projects.
- [`protean add`](./reference/cli/project/add.md): Scaffold a new element slice, or preview its files with `--dry-run`.
- [Project Commands](./reference/cli/project/index.md): Commands for creating, exploring, and working with projects.
- [`protean shell`](./reference/cli/project/shell.md): Interactive shell with the domain pre-loaded.
- [`protean server`](./reference/cli/runtime/server.md): Run the async background message processing server.
- [`protean mcp`](./reference/cli/runtime/mcp.md): Run the MCP server that exposes framework tools to a coding agent.
- [`protean observatory`](./reference/cli/runtime/observatory.md): Run the Observatory dashboard on its own port.
- [`protean subscriptions`](./reference/cli/runtime/subscriptions.md): Show subscription lag and health for every handler.
- [`protean recover`](./reference/cli/runtime/recover.md): Find and reset stale checkpoints after an event-store restore.
- [Runtime Commands](./reference/cli/runtime/index.md): Commands for running and monitoring the async processing server.
- [`protean docs`](./reference/cli/project/docs.md): Live preview server for documentation.
- [`protean dx`](./reference/cli/project/dx.md): Write and maintain a project's agent-facing files (AGENTS.md, the CLAUDE.md bridge, `.mcp.json`, and the per-editor files for Cursor, Copilot, and opencode), version-coupled to the installed framework.
- [`protean test`](./community/contributing/testing.md): Run Protean's framework test suite (development only).
- [`protean ir show`](./reference/cli/ir.md): Display the domain's IR as JSON or a human-readable summary.
- [`protean schema`](./reference/cli/schema.md): Generate and inspect JSON Schema files for data-carrying domain elements.
- [`protean snapshot`](./reference/cli/data/snapshot.md): Create snapshots for event-sourced aggregates.
- [`protean projection`](./reference/cli/data/projection.md): Rebuild projections by replaying events from the event store.
- [`protean events`](./reference/cli/data/events.md): Inspect the event store: read streams, view stats, search events, trace aggregate history, and follow causal chains as a tree or flat table.
- [`protean eventstore`](./reference/cli/data/eventstore.md): Run a read-only integrity check over the event store, reporting gaps, non-monotonic positions, duplicate ids, and snapshots ahead of their stream, print the SQL that creates the `sql` event store's tables, and delete the `sql` event store's events that snapshots cover and every subscription read.
- [`protean eventstore dlq`](./reference/cli/data/eventstore-dlq.md): List, inspect, replay, and purge event-store positions that exhausted their retries.
- [`protean db`](./reference/cli/data/database.md): Set up, drop, truncate, and migrate database tables.
- [`protean dlq`](./reference/cli/data/dlq.md): List, inspect, replay, and purge messages in broker dead letter queues.
- [`protean outbox`](./reference/cli/data/outbox.md): Reconcile the outbox with the event store and release halted partition keys.
- [`protean idempotency`](./reference/cli/data/idempotency.md): Prune consume-side idempotency markers.
- [Data Commands](./reference/cli/data/index.md): Commands for managing databases, event stores, and data inspection.
- [Type Checking](./reference/type-checking/index.md): What pyright and mypy check, and how to set up the optional mypy plugin.
- [Architecture Fitness Functions](./guides/architecture-fitness-functions.md): Enforce DDD architectural decisions on every commit with `protean check`.
- [Fitness Function Catalog](./reference/fitness-functions.md): Every diagnostic rule, its rationale, and its fix.
- [Init & Runtime Diagnostics](./reference/init-diagnostics.md): The coded exceptions raised at init and by runtime accessors, each with its rationale and fix.
- [Exceptions](./reference/exceptions.md): Every public exception, what raises it, and what to do about it.

### Test Your Application

- [Compatibility Checking](./guides/compatibility-checking.md): Detect breaking changes to your domain model with IR diffing, pre-commit hooks, and CI integration.
- [Testing Strategy](./guides/testing/index.md): Layered testing approach with fast in-memory adapters.
- [Domain Model Tests](./guides/testing/domain-model-tests.md): Unit tests for aggregates, entities, value objects, and invariants.
- [Application Tests](./guides/testing/application-tests.md): Validate commands, handlers, and services.
- [Event Sourcing Tests](./guides/testing/event-sourcing-tests.md): Fluent test DSL for event-sourced aggregates using `protean.testing.given`.
- [Integration Tests](./guides/testing/integration-tests.md): Verify behavior with real infrastructure.
- [Test Query Shape](./guides/testing/query-shape-tests.md): Assert query count and shape to catch query-cost regressions.
- [Fixtures and Patterns](./guides/testing/fixtures-and-patterns.md): Reusable pytest fixtures and conftest recipes.
- [Pytest Plugin Reference](./reference/testing/pytest-plugin.md): `--protean-env`, `--update-snapshots`, and the registered markers.

### Write an Adapter

- [Write an Adapter](./guides/write-an-adapter/index.md): Add an adapter to Protean itself. The section has guides for event stores, caches, brokers and databases.
- [Write an Event-Store Adapter](./guides/write-an-adapter/event-store.md): Implement `EventStorePort`, register the adapter, and run the event-store conformance suite.
- [Write a Cache Adapter](./guides/write-an-adapter/cache.md): Implement `CachePort`, register the adapter, and run the cache conformance suite.
- [Write a Broker Adapter](./guides/write-an-adapter/broker.md): Implement `BrokerPort`, register the adapter, and run the broker conformance suite.
- [Write a Database Adapter](./guides/write-an-adapter/database.md): Implement the database Ports, register the adapter, and run the database conformance suite.

---

## Python API Reference

Auto-generated documentation from source code docstrings.

- [API Reference Overview](./api/index.md): Landing page for the Python API reference.
- [Domain](./api/domain.md): The central registry class.
- [Aggregate](./api/aggregate.md): Aggregate root entity base class.
- [Entity](./api/entity.md): Entity base class.
- [ValueObject](./api/value-object.md): Immutable value object base class.
- [Messages](./api/messages.md): Command, Event and Query.
- [Handlers](./api/handlers.md): CommandHandler, EventHandler and QueryHandler.
- [Services](./api/services.md): ApplicationService and DomainService.
- [Repository](./api/repository.md): Repository base class.
- [UnitOfWork](./api/unit-of-work.md): Transaction boundary.
- [QuerySet](./api/queryset.md): Chainable query builder, and the `ResultSet` it returns.
- [DatabaseModel](./api/database-model.md): Database model base class.
- [Read Models](./api/read-models.md): Projection and Projector.
- [Event Processing](./api/event-processing.md): Subscriber, ProcessManager and Upcaster.
- [Fields](./api/fields/index.md): All field types and FieldSpec.
- [Ports](./api/ports/index.md): Adapter interface contracts.
- [Exceptions API](./api/exceptions.md): `ValidationError` and its messages.
- [Testing DSL](./api/testing.md): Fluent test helpers for event-sourced aggregates, and `DomainFixture`.

---

## Core Concepts

Architectural theory and the building blocks of domain-driven systems.

- [Concepts](./concepts/index.md): The foundational ideas, architectural patterns, design decisions, and internals behind Protean.
- [Comparisons](./concepts/comparisons.md): How Protean compares with FastAPI and SQLAlchemy, Django, the `eventsourcing` library, KurrentDB, Axon Framework and Marten.

### Foundations

- [Foundations](./concepts/foundations/index.md): The concepts that underpin Domain-Driven Design and Protean's approach to modeling.
- [Ubiquitous Language](./concepts/foundations/ubiquitous-language.md): The shared vocabulary between domain experts and developers.
- [Bounded Contexts](./concepts/foundations/bounded-contexts.md): Boundaries within which a domain model is defined and applicable.
- [Analysis Model](./concepts/foundations/analysis-model.md): Bridging the gap between domain understanding and software implementation.
- [Identity](./concepts/foundations/identity.md): The property that distinguishes one domain object from all others.
- [Invariants](./concepts/foundations/invariants.md): Business rules that must always hold true within a domain concept.
- [Changing State](./concepts/foundations/changing-state.md): Principles governing how state transitions occur in DDD.
- [Streams](./concepts/foundations/streams.md): The primary unit of organization in evented systems.

### Architecture Patterns

- [Architecture Patterns](./concepts/architecture/index.md): The three architectural approaches Protean supports, each building on the previous one.
- [Domain-Driven Design](./concepts/architecture/ddd.md): The core DDD pattern, with a workflow diagram.
- [CQRS](./concepts/architecture/cqrs.md): Separating read and write responsibilities.
- [Event Sourcing](./concepts/architecture/event-sourcing.md): Deriving state from replaying event sequences.
- [Choosing an Aggregate's Storage](./concepts/architecture/architecture-decision.md): When to event-source an aggregate and when to store its current state.

### Building Blocks

- [Domain Elements Overview](./concepts/building-blocks/index.md): Tactical patterns organized into four layers.
- [Aggregates](./concepts/building-blocks/aggregates.md): Clusters of objects treated as a single unit for data changes.
- [Entities](./concepts/building-blocks/entities.md): Mutable objects with distinct identity.
- [Value Objects](./concepts/building-blocks/value-objects.md): Immutable elements distinguished by properties.
- [Domain Services](./concepts/building-blocks/domain-services.md): Domain logic that doesn't fit within aggregates.
- [Events](./concepts/building-blocks/events.md): Immutable facts indicating state changes.
- [Commands](./concepts/building-blocks/commands.md): Intentions to change system state.
- [Command Handlers](./concepts/building-blocks/command-handlers.md): Process commands and execute domain logic.
- [Event Handlers](./concepts/building-blocks/event-handlers.md): React to events with side effects and state synchronization.
- [Application Services](./concepts/building-blocks/application-services.md): Coordinate use cases at the boundary between external world and domain.
- [Repositories](./concepts/building-blocks/repositories.md): Collection-oriented persistence abstraction for aggregates.
- [Subscribers](./concepts/building-blocks/subscribers.md): Consume messages from external brokers.
- [Projections](./concepts/building-blocks/projections.md): Read-optimized denormalized views.
- [Projectors](./concepts/building-blocks/projectors.md): Specialized event handlers that maintain projections.
- [Queries](./concepts/building-blocks/queries.md): Immutable, validated read intents targeting a projection.
- [Query Handlers](./concepts/building-blocks/query-handlers.md): Process queries and return read-side results from projections.
- [Process Managers](./concepts/building-blocks/process-managers.md): Stateful coordinators for multi-step processes across aggregates.

### Architecture Checks

- [Behavioral Analysis](./concepts/protean-check/behavioral-analysis.md): How `protean check` reads method bodies through read-only layers over the parsed source.
- [`ADAPTER_CALL_IN_DOMAIN`](./concepts/protean-check/rules/adapter-call-from-domain.md): A domain element method that calls a concrete adapter under `protean.adapters`.
- [`UNBOUNDED_INDEXED_STRING`](./concepts/protean-check/rules/unbounded-indexed-string.md): An aggregate field that is both indexed and an unbounded string or `bytes` field.
- [`UNINDEXED_FILTER_PATH`](./concepts/protean-check/rules/unindexed-filter-path.md): An aggregate field that a repository query filters on and no declared index covers.
- [`ENUM_COMPARED_WITH_RAW_VALUE`](./concepts/protean-check/rules/enum-compared-with-raw-value.md): A method that compares an Enum field with a raw value, such as a text or an `int`.
- [`VALUE_OBJECT_ENTITY_MISMATCH`](./concepts/protean-check/rules/value-object-entity-mismatch.md): A value object that lacks a field of the entity it is converted to, or declares a different type or limit for one.

---

## Adapters

Plug-in infrastructure that keeps your domain code free of technology
dependencies.

- [Ports and Adapters](./concepts/ports-and-adapters/index.md): Hexagonal Architecture in Protean.
- [Adapters Catalog](./reference/adapters/index.md): Available database, broker, cache, and event store adapters.

### Database

- [Databases](./reference/adapters/database/index.md): Overview of supported database adapters, capabilities, and adapter registry.
- [Memory](./reference/adapters/database/memory.md): Default in-memory provider for development and testing.
- [SQLite](./reference/adapters/database/sqlite.md): File-based relational provider using SQLAlchemy.
- [PostgreSQL](./reference/adapters/database/postgresql.md): SQLAlchemy-based adapter for PostgreSQL.
- [MySQL](./reference/adapters/database/mysql.md): SQLAlchemy and PyMySQL adapter for MySQL and MariaDB.
- [MSSQL](./reference/adapters/database/mssql.md): SQLAlchemy and pyodbc adapter for Microsoft SQL Server.
- [Elasticsearch](./reference/adapters/database/elasticsearch.md): Document store adapter for search and analytics.

### Brokers

- [Broker Overview](./reference/adapters/broker/index.md): Unified interface for message broker implementations.
- [Inline Broker](./reference/adapters/broker/inline.md): Synchronous in-memory broker for development and testing.
- [Redis Streams](./reference/adapters/broker/redis.md): Durable ordered messaging with consumer groups.
- [Broker Partitioning Contract](./reference/adapters/broker/partitioning.md): The port contract an adapter implements to support `sequential_by`: partition discovery and fenced ownership leases, plus the separate stream retention contract.
- [Redis PubSub](./reference/adapters/broker/redis-pubsub.md): Redis Lists-based queuing with consumer groups.

### Caches

- [Cache Overview](./reference/adapters/cache/index.md): Cache port interface, available providers, and configuration.
- [Redis Cache](./reference/adapters/cache/redis.md): Persistent distributed cache with TTL support.

### Event Stores

- [Event Store Overview](./reference/adapters/eventstore/index.md): Event store port, core operations, temporal queries, and causation tracing.
- [MessageDB](./reference/adapters/eventstore/message-db.md): MessageDB event store adapter.
- [SQL event store](./reference/adapters/eventstore/sql.md): Event store on a SQLite file or a PostgreSQL database.

---

## Patterns & Recipes

In-depth guides for recurring patterns in domain-driven applications.
These span multiple domain elements and represent good practices that
Protean supports but does not enforce.

- [Patterns](./patterns/index.md): Recurring design problems, what to do about each, and when the guidance does not apply.

### Aggregate Design

- [Design Small Aggregates](./patterns/design-small-aggregates.md): Draw boundaries around consistency requirements, not data relationships.
- [One Aggregate Per Transaction](./patterns/one-aggregate-per-transaction.md): Modify one aggregate per handler; use events for cross-aggregate side effects.
- [Optimistic Concurrency as a Design Tool](./patterns/optimistic-concurrency-as-design-tool.md): Classify version conflicts by business meaning: last-writer-wins, business rejection, or conditional merge.
- [Designing for Concurrent Event Processing](./patterns/designing-for-concurrent-event-processing.md): Prevent race conditions when multiple handlers process events for the same aggregate concurrently.
- [Encapsulate State Changes](./patterns/encapsulate-state-changes.md): Express every state change as a named method capturing business intent.
- [Replace Primitives with Value Objects](./patterns/replace-primitives-with-value-objects.md): Extract strings and numbers into value objects with format rules and operations.
- [Factory Methods for Aggregate Creation](./patterns/factory-methods-for-aggregate-creation.md): Encapsulate complex construction in factory classmethods on the aggregate or standalone factory classes.
- [Model Aggregate Lifecycle as a State Machine](./patterns/aggregate-state-machines.md): Define explicit lifecycle states and guarded transition methods to enforce valid state changes.

### Event-Driven Patterns

- [Design Events for Consumers](./patterns/design-events-for-consumers.md): Events carry enough context for consumers to act independently.
- [Idempotent Event Handlers](./patterns/idempotent-event-handlers.md): Produce the same result whether an event is processed once or many times.
- [Event Versioning and Evolution](./patterns/event-versioning-and-evolution.md): Evolve event schemas without breaking consumers or the event store.
- [Command Idempotency](./patterns/command-idempotency.md): Ensure processing the same command twice produces the same effect.
- [Calling External Systems from Handlers](./patterns/calling-external-systems-from-handlers.md): A handler method persists or calls out, never both; split them, chain the call to an event, and apply a multi-facet sync in one command handler method.
- [Coordinating Long-Running Processes](./patterns/coordinating-long-running-processes.md): Use a process manager to coordinate multi-step workflows across aggregates, with idempotent handlers, compensation, and timeout strategies.
- [Message Tracing in Event-Driven Systems](./patterns/message-tracing.md): Correlation and causation IDs for end-to-end traceability across commands and events.
- [Enrich Messages with Cross-Cutting Metadata](./patterns/message-enrichment.md): Inject tenant IDs, user context, and request trace IDs into events and commands via enrichment hooks, keeping the domain model clean.
- [Multi-Tenancy in Event-Driven Systems](./patterns/multi-tenancy.md): Row-level tenant isolation using enrichers, `metadata.extensions`, and automatic context propagation through async processing.
- [CloudEvents as a Boundary Contract](./patterns/cloudevents-interoperability.md): Serialize Protean events to the CloudEvents v1.0 standard at system boundaries; use `to_cloudevent()` and `from_cloudevent()` as an anti-corruption layer for interoperability.

### Architecture & Quality

- [Organize by Domain Concept](./patterns/organize-by-domain-concept.md): The folder tree owns domain concepts; the framework carries layer metadata. Organize by aggregate, colocate capabilities, separate projections.
- [Index Aggregates for Query Paths](./patterns/index-aggregates-for-query-paths.md): Declare indexes for the query paths an aggregate actually has; match composite order to filter-then-sort; keep hot-set indexes small with partial indexes.
- [Validation Layering](./patterns/validation-layering.md): Different validation belongs at different layers: fields, value objects, invariants, handlers.
- [Model Reference Data as Domain Concepts](./patterns/model-reference-data.md): Avoid the One True Lookup Table; model each kind as an enumeration value object or an aggregate keyed by its natural code.
- [Track Audit and Lifecycle Fields](./patterns/track-audit-fields.md): Stamp `created_at`/`updated_at` and `created_by`/`updated_by` via an abstract base with `timestamp(on="create")` and `timestamp(on="save")` fields and a pre-persist enricher, instead of hand-writing them in every mutator.
- [Thin Handlers, Rich Domain](./patterns/thin-handlers-rich-domain.md): Handlers orchestrate; aggregates and domain services contain all logic.
- [Choose Between Application Services and Command Handlers](./patterns/application-service-vs-command-handler.md): Decision tree for choosing synchronous application services vs async command handlers.
- [Design Projection Granularity Around Consumer Needs](./patterns/projection-granularity.md): Shape projections around UI views and API resources, not domain entities or endpoints.
- [Treat Projection Rebuilds as a Deployment Strategy](./patterns/projection-rebuilds-as-deployment.md): Rebuild projections from the event store instead of migrating database schemas.
- [Bridge the Eventual Consistency Gap in User Interfaces](./patterns/eventual-consistency-in-uis.md): Three strategies (optimistic UI, write-side result, version polling) to handle the CQRS read/write delay.
- [Testing Domain Logic in Isolation](./patterns/testing-domain-logic-in-isolation.md): Test aggregates and value objects directly, without infrastructure.

### Identity & Communication

- [Creating Identities Early](./patterns/creating-identities-early.md): Generate aggregate identities at creation, not at the database.
- [Connecting Concepts Across Bounded Contexts](./patterns/connect-concepts-across-domains.md): Synchronize the same real-world concept across multiple contexts.
- [Consuming Events from Other Domains](./patterns/consuming-events-from-other-domains.md): Subscribers as anti-corruption layers for external events.
- [Sharing Event Classes Across Domains](./patterns/sharing-event-classes-across-domains.md): Share schemas, not code; use contract tests for compatibility.
- [Use Fact Events as Cross-Context Integration Contracts](./patterns/fact-events-as-integration-contracts.md): Publish full aggregate snapshots for external consumers instead of forcing them to reconstruct state from granular deltas.
- [Publishing Events to External Brokers](./patterns/publishing-events-to-external-brokers.md): Deliver published events to external brokers via the outbox with independent retry, failure isolation, and stripped metadata envelopes.

### Testing & Infrastructure

- [Dual-Mode Testing with Memory and Real Adapters](./patterns/dual-mode-testing.md): Run the same tests against in-memory adapters or real infrastructure with `--protean-env`.
- [Test Event-Driven Flows End-to-End](./patterns/testing-event-driven-flows.md): Three testing levels for event chains: domain model tests, application tests with sync processing, and integration tests with the async engine.
- [Setting Up and Tearing Down Databases for Tests](./patterns/setting-up-and-tearing-down-database-for-tests.md): Set up and tear down the database schema separately from test data, for fast, isolated integration tests.

### Operations

- [Running Data Migrations with Priority Lanes](./patterns/running-data-migrations-with-priority-lanes.md): Route migration events to a separate backfill lane so they do not block production event processing.
- [Moving Between Event Stores](./patterns/moving-between-event-stores.md): Copy events and commands to a new event store at the same stream positions, and move each subscription to the end of the new store.
- [Classify and Handle Async Processing Errors](./patterns/classify-async-processing-errors.md): Override `handle_error()` to classify failures as transient, data, or logic errors and route each to the right recovery path.
- [Expiring Stale Commands](./patterns/expiring-stale-commands.md): Give a command a deadline so a handler skips it once the intent has lapsed.
- [Temporal Queries for Audit, Debugging, and Compliance](./patterns/temporal-queries.md): Use `at_version` and `as_of` on event-sourced repositories for compliance audits, incident investigation, and customer support.

---

## Internals

Design reasoning and internal architecture for contributors and advanced users.

- [Internals Overview](./concepts/internals/index.md): The design reasoning behind Protean's internal architecture.
- [Field System](./concepts/internals/field-system.md): How FieldSpec translates domain vocabulary to Pydantic, and why three definition styles are supported.
- [Shadow Fields](./concepts/internals/shadow-fields.md): How ValueObject and Reference fields map to flat database columns through shadow fields.
- [QuerySet internals](./concepts/internals/query-system.md): How the Repository → QuerySet → DAO service → adapter DAO chain works, Q object expression trees, lookup resolution, and lazy evaluation.
- [Event Sourcing](./concepts/internals/event-sourcing.md): How `raise_()` invokes `@apply` handlers, aggregate reconstitution, version tracking, and causation chain traversal algorithms.
- [Event Upcasting](./concepts/internals/event-upcasting.md): How old event payloads are transparently transformed to the current schema during deserialization.
- [Intermediate Representation](./concepts/internals/ir.md): What the IR records about a domain model, what it leaves out, and why.

---

## Migration

- [Compatibility Reference](./reference/compatibility/index.md): Breaking change rules, deprecation lifecycle, and config.toml reference.
- [IR Specification](./reference/ir-specification.md): Every key of the IR document, the rules for tools that read it, and its JSON Schema.
- [Migration Guides](./reference/migration/index.md): Guides for upgrading between Protean versions.
- [Migrating to 0.19](./reference/migration/v0-19.md): Upgrade guide for the 0.19 release. Lists each change that may need action, from the Python 3.12 requirement to outbox and schema changes.
- [Migrating to 0.18](./reference/migration/v0-18.md): Upgrade guide for the 0.18 release. Covers the smaller default dependency set: the web/observatory stack, the shell, and the scaffolder now need an install extra.
- [Migrating to 0.17](./reference/migration/v0-17.md): Upgrade guide for the 0.17 API-consolidation release. Covers the `event_sourced` option rename, the internalized `is_fact_event` option, and the email subsystem deprecation.
- [Migrating to 0.16](./reference/migration/v0-16.md): Upgrade guide for the 0.16 stability release. Covers the outbox column-bounds structural change and its per-backend `ALTER TABLE` recipes.
- [Migrating to 0.15](./reference/migration/v0-15.md): Upgrade guide for the Pydantic v2 foundation release. Covers breaking changes, field style migration, and new features.

---

## Reference

- [Reference Overview](./reference/index.md): Lookup documentation for options, field types, CLI commands, adapter settings, and API details.
- [Glossary](./glossary.md): Definitions of key terms.
- [Philosophy & Design Principles](./concepts/philosophy/index.md): The convictions that guide Protean's design.
- [The Always-Valid Domain](./concepts/philosophy/always-valid.md): How four validation layers guarantee domain objects are never invalid.
- [Applicability Charter](./reference/applicability.md): What Protean is a good fit for, and the shapes of systems it is not, with the reason in each case.
- [Consistency & Delivery Guarantees](./reference/guarantees.md): The ordering,
  delivery, consistency, and isolation guarantees of each port and adapter.
  Conformance and property tests cite this contract.
- [Versioning Policy](./reference/versioning-policy.md): What a version number promises: code that runs warning-free on 1.N runs unmodified on 1.N+1.
- [Stable Surface](./reference/stable-surface.md): Which imports, options, config keys, and commands the compatibility contract covers, tier by tier.
- [Security Considerations](./reference/security.md): What the framework does about security, what it leaves to you, and the settings that affect it.
- [Troubleshooting](./reference/troubleshooting.md): Common problems and how to debug each one.
- [Why Protean?](./why-protean.md): Four capabilities that set Protean apart: domain compiler, always-valid domain, progressive architecture, infrastructure portability.

---

## Testing

- [Testing Reference](./reference/testing/index.md): Testing tools and plugins.
- [Pytest Plugin](./reference/testing/pytest-plugin.md): Protean's pytest integration and fixtures.
- [Adapter Conformance Testing](./reference/testing/conformance.md): Verify that custom adapters correctly implement their declared capabilities using the `protean test test-adapter` CLI and pytest plugin.

---

## Community

- [Community](./community/index.md): Get help and connect with other Protean users.
- [Development Setup](./community/contributing/setup.md): Set up Protean locally for contributing.
- [Testing Protean](./community/contributing/testing.md): Test strategy, fixtures, and running the suite.
- [Writing Docstrings and Comments](./community/contributing/docstrings.md): When Protean code gets a docstring or a comment, how each reads, and the ruff rules that check them.
- [Mutation Testing](./community/contributing/mutation-testing.md): Find under-asserted code paths with `make mutation` and close them with new tests.
- [Performance Audit](./community/contributing/performance-audit.md): Rank hidden costs in the framework with `make perf-audit`.
- [Adding Telemetry](./community/contributing/telemetry.md): Conventions for adding a span or a metric to the framework.
