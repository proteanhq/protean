# Contents

A complete listing of every page in the Protean documentation. Use your browser's search (`Ctrl+F` / `Cmd+F`) to find any topic.

______________________________________________________________________

## Getting Started

- [Installation](https://docs.proteanhq.com/dev/guides/getting-started/installation/index.md): Set up Python and install Protean.
- [Hello, Protean!](https://docs.proteanhq.com/dev/guides/getting-started/hello/index.md): Define, save, and load your first aggregate in under 20 lines.
- [Quickstart](https://docs.proteanhq.com/dev/guides/getting-started/quickstart/index.md): Build a domain in 5 minutes with in-memory adapters.

### Tutorial: Building Bookshelf

A guided, hands-on tutorial building a complete online bookstore.

- [Tutorial: Building Bookshelf](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/index.md): What the Bookshelf tutorial builds and how its five parts are organized.

**Part I: Building the Domain**

- [1. Your First Aggregate](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/01-your-first-aggregate/index.md): Create the foundation with a working Book aggregate.
- [2. Rich Fields and Value Objects](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/02-fields-and-value-objects/index.md): Add rich field types and create Money and Address value objects.
- [3. Entities and Associations](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/03-entities-and-associations/index.md): Build the Order aggregate with child entities.
- [4. Business Rules](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/04-business-rules/index.md): Add invariants and encapsulate behavior in aggregate methods.

**Part II: Making It Real**

- [5. Commands and Handlers](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/05-commands/index.md): Formalize state changes with commands and command handlers.
- [6. Events and Reactions](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/06-events-and-reactions/index.md): Define events, raise them from aggregates, and react with handlers.
- [7. Projections](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/07-projections/index.md): Build read-optimized views from events.
- [8. Connecting a Real Database](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/08-persistence/index.md): Switch to PostgreSQL with a configuration change.
- [9. Structuring the Project](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/09-project-structure/index.md): Organize domain code into a proper project layout with auto-discovery.
- [10. Exposing the Domain Through an API](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/10-api/index.md): Build a FastAPI web layer for commands and projections.
- [11. Testing Your Domain](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/11-testing/index.md): Testing strategies for every layer of the application.

**Part III: Growing the System**

- [12. Going Async with the Server](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/12-going-async/index.md): Move side effects to background processing with the Protean server.
- [13. Domain Services](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/13-domain-services/index.md): Cross-aggregate business logic with domain services.
- [14. Subscribers](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/14-subscribers/index.md): Consume messages from external systems.
- [15. Fact Events](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/15-fact-events/index.md): Auto-generated snapshots for reporting pipelines.

**Part IV: Production Operations**

- [16. Message Tracing](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/16-message-tracing/index.md): Track commands and events with correlation and causation IDs.
- [17. Dead Letter Queues](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/17-dead-letter-queues/index.md): Inspect, replay, and purge failed messages.
- [18. Monitoring Subscription Health](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/18-monitoring/index.md): Monitor subscription health with the Observatory dashboard.
- [19. Priority Lanes](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/19-priority-lanes/index.md): Bulk imports without starving production traffic.

**Part V: System Mastery**

- [20. Process Managers](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/20-process-managers/index.md): Orchestrate multi-step workflows with compensation.
- [21. Advanced Query Patterns](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/21-query-patterns/index.md): Filtering, sorting, pagination, and cross-aggregate projections.
- [22. The Full Picture](https://docs.proteanhq.com/dev/guides/getting-started/tutorial/22-full-picture/index.md): Complete architecture reference and where to go next.

### Tutorial: Building Fidelis

A guided, hands-on tutorial building an event-sourced digital banking ledger.

- [Tutorial: Building Fidelis](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/index.md): What the Fidelis tutorial builds and how its five parts are organized.

**Part I: Building the Foundation**

- [1. The Faithful Ledger](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/01-the-faithful-ledger/index.md): Create an event-sourced Account aggregate that records every state change as an event.
- [2. Deposits and Withdrawals](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/02-deposits-and-withdrawals/index.md): Add several event types to one aggregate and apply each to its state.
- [3. Commands and the Pipeline](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/03-commands-and-pipeline/index.md): Give external callers a contract with commands and command handlers.
- [4. Business Rules](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/04-business-rules/index.md): Add invariants that are checked after every state change.
- [5. Testing the Ledger](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/05-testing-the-ledger/index.md): Test the aggregate with the `given()` testing DSL.

**Part II: Growing the Platform**

- [6. The Account Dashboard](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/06-account-dashboard/index.md): Build a read-optimized projection and a projector that keeps it current.
- [7. Reacting to Events](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/07-reacting-to-events/index.md): Trigger side effects with event handlers.
- [8. Going Async](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/08-going-async/index.md): Configure Redis, the outbox, and the server for asynchronous event processing.
- [9. Transferring Funds](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/09-transferring-funds/index.md): Coordinate a transfer across two accounts with a process manager.
- [10. Entities Inside Aggregates](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/10-entities-inside-aggregates/index.md): Add a child entity to an event-sourced aggregate.

**Part III: Evolution and Adaptation**

- [11. Event Upcasting](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/11-event-upcasting/index.md): Add a field to an event and transform old events when they are read.
- [12. Snapshots](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/12-snapshots/index.md): Load high-volume aggregates from a snapshot plus the events after it.
- [13. Temporal Queries](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/13-temporal-queries/index.md): Reconstruct an aggregate at a past version or point in time.
- [14. External Integrations](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/14-connecting-outside-world/index.md): Consume external messages with a subscriber and add metadata with enrichers.

**Part IV: Production Operations**

- [15. Fact Events](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/15-fact-events/index.md): Emit the complete current state of an aggregate on every change.
- [16. Message Tracing](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/16-message-tracing/index.md): Follow the causal chain of a command through correlation and causation IDs.
- [17. Dead Letter Queues](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/17-dead-letter-queues/index.md): Find, diagnose, and replay messages that failed after retries.
- [18. Monitoring Subscription Health](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/18-monitoring-health/index.md): Watch subscription lag and failures before users report them.
- [19. Priority Lanes](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/19-priority-lanes/index.md): Run a bulk migration without starving production traffic.

**Part V: Mastery**

- [20. Rebuilding Projections](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/20-rebuilding-projections/index.md): Truncate a projection and rebuild it by replaying events.
- [21. The Event Store as a Database](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/21-event-store-database/index.md): Read, search, and count events directly in the event store.
- [22. The Full Picture](https://docs.proteanhq.com/dev/guides/getting-started/es-tutorial/22-the-full-picture/index.md): Review the full architecture, a multi-aggregate projection, and the production configuration.

______________________________________________________________________

## Guides

Comprehensive reference organized by topic. Each guide covers one area in detail.

- [Guide Overview](https://docs.proteanhq.com/dev/guides/index.md): How the guides are organized and where to start.
- [How Do I...?](https://docs.proteanhq.com/dev/how-do-i/index.md): Task-oriented index: find the right guide by what you're trying to do.

### Choose a Path

- [Architectural Pathways](https://docs.proteanhq.com/dev/guides/pathways/index.md): Three approaches that share one domain model and differ in how requests reach an aggregate and how it stores its state.
- [DDD Pathway](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md): Aggregates, application services, and repositories.
- [CQRS Pathway](https://docs.proteanhq.com/dev/guides/pathways/cqrs/index.md): Separate reads from writes with commands and projections.
- [Event Sourcing Pathway](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md): Derive state from event replay.
- [Migrating Between Architectures](https://docs.proteanhq.com/dev/guides/pathways/migrating-between-architectures/index.md): Code changes to add commands to a domain that uses application services, and to event-source an aggregate.

### Set Up the Domain

- [The Domain Object](https://docs.proteanhq.com/dev/guides/compose-a-domain/index.md): The composition root that registers elements, holds configuration, and connects adapters.
- [Register Elements](https://docs.proteanhq.com/dev/guides/compose-a-domain/register-elements/index.md): How elements register themselves with the domain.
- [Initialize the Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/initialize-domain/index.md): Call `init()` to wire everything together.
- [Activate the Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/activate-domain/index.md): Bind the domain to a context for use.
- [When to Compose](https://docs.proteanhq.com/dev/guides/compose-a-domain/when-to-compose/index.md): Lifecycle and timing of domain composition.
- [Configure for Production](https://docs.proteanhq.com/dev/guides/compose-a-domain/production-configuration/index.md): Environment overlays, env var substitution, adapter selection.
- [Run Schema Migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md): Change tables with migrations from the dev box, through CI, to production.
- [Choosing Adapters](https://docs.proteanhq.com/dev/guides/compose-a-domain/choosing-adapters/index.md): Pick the right database, broker, event store, and cache for each workload.
- [Inspecting the IR](https://docs.proteanhq.com/dev/guides/compose-a-domain/inspecting-the-ir/index.md): Generate and explore the domain's Intermediate Representation.
- [Schema Generation](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-generation/index.md): Generate JSON Schema files for domain elements.
- [Domain Elements Reference](https://docs.proteanhq.com/dev/reference/domain-elements/index.md): Element bases, the object model, and identity configuration.
- [Domain Constructor](https://docs.proteanhq.com/dev/reference/domain-elements/domain-constructor/index.md): `Domain()` parameters: root_path, name, config, identity_function.
- [Element Bases](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/index.md): The base class of each element kind and its class keywords.
- [Object Model](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/index.md): Common structure and traits shared by all domain elements.

### Define Domain Elements

- [Defining Concepts](https://docs.proteanhq.com/dev/guides/domain-definition/index.md): Foundational domain concepts using DDD tactical patterns.
- [Aggregates](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md): Model domain concepts with unique identity.
- [Entities](https://docs.proteanhq.com/dev/guides/domain-definition/entities/index.md): Objects with identity that compose aggregates.
- [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md): Immutable descriptive objects identified by their attributes.
- [Fields](https://docs.proteanhq.com/dev/guides/domain-definition/fields/index.md): Declare attributes on domain elements: types, required flags, defaults, constraints, validators.
- [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md): Declare composite, unique, partial, and covering indexes on aggregates and entities.
- [Identity](https://docs.proteanhq.com/dev/guides/domain-definition/identity/index.md): Configure identity generation: UUIDs, integers, user-supplied keys, or a custom function.
- [Expressing Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md): Model associations between domain elements.
- [Events](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md): Model past changes as discrete, meaningful facts.
- [Choosing Element Types](https://docs.proteanhq.com/dev/concepts/building-blocks/choosing-element-types/index.md): Checklists and decision flows for choosing element types.

**Field & Identity Reference**

- [Fields Overview](https://docs.proteanhq.com/dev/reference/fields/index.md): Field types, attributes, options, and functionalities.
- [Defining Fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/index.md): Three styles for declaring fields, and the legal field types.
- [Simple Fields](https://docs.proteanhq.com/dev/reference/fields/simple-fields/index.md): String, Text, Integer, Float, Boolean, and other primitives.
- [Container Fields](https://docs.proteanhq.com/dev/reference/fields/container-fields/index.md): Fields that hold and embed value objects.
- [Association Fields](https://docs.proteanhq.com/dev/reference/fields/association-fields/index.md): HasOne, HasMany, and Reference fields for relationships.
- [Common Arguments](https://docs.proteanhq.com/dev/reference/fields/arguments/index.md): Shared field arguments like `required`, `default`, and `description`.
- [Custom Fields](https://docs.proteanhq.com/dev/reference/fields/custom-fields/index.md): Build a field over a Python type that has no built-in factory.
- [Identity Reference](https://docs.proteanhq.com/dev/reference/domain-elements/identity/index.md): Identity strategies, types, generated values and errors.
- [Indexes Reference](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md): The `Index` API, options, dialect support matrix, and `Index.from_sql` escape hatch.

### Add Rules and Behavior

- [Domain Behavior](https://docs.proteanhq.com/dev/guides/domain-behavior/index.md): Enforcing business rules through validations, invariants, and methods.
- [Validations](https://docs.proteanhq.com/dev/guides/domain-behavior/validations/index.md): Field-level validation using types, options, and custom validators.
- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Business rules that must always hold true within an aggregate.
- [Mutating Aggregates](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md): Modify state through named methods reflecting actions and events.
- [Status Transitions](https://docs.proteanhq.com/dev/guides/domain-behavior/status-transitions/index.md): Enforce lifecycle state machines with the Status field.
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): Notify other parts of the system through domain events.
- [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md): Register hooks that add custom metadata to every event and command.
- [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md): Track the causal chain of commands and events, traverse it programmatically, and follow the IDs across HTTP headers, OTEL spans, Observatory traces, structured logging, and cross-service boundaries.
- [Explore Your Domain in the Observatory](https://docs.proteanhq.com/dev/guides/observability/exploring-your-domain/index.md): Use the Observatory's Domain Visualizer (topology, event flows, process managers) and Timeline (event browser, correlation chains, traces) to navigate a running domain.
- [Domain Services](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md): Complex domain logic that spans multiple aggregates.
- [Error Handling](https://docs.proteanhq.com/dev/guides/domain-behavior/error-handling/index.md): Raise, propagate, and handle domain exceptions.

### Change State

- [Changing State](https://docs.proteanhq.com/dev/guides/change-state/index.md): Mechanisms for state changes: services, commands, and handlers.
- [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md): Bridge between the API layer and the domain model.
- [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md): Data transfer objects expressing intention to change state.
- [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md): Process commands and execute domain logic.
- [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md): Define custom repositories, the DAO layer, and database-specific persistence.
- [Persist Aggregates](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md): Save aggregates using a repository's `add` method.
- [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md): QuerySets, filtering, Q objects, bulk operations, and result navigation.
- [Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md): Reconstitute event-sourced aggregates at a specific version or point in time.
- [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md): Automatic transaction management for aggregate changes.
- [Custom Database Models](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md): Override auto-generated storage schemas with adapter-specific tuning.
- [Event Store Setup](https://docs.proteanhq.com/dev/guides/change-state/event-store-setup/index.md): Choose, configure, and operate an event store.
- [Snapshots](https://docs.proteanhq.com/dev/guides/change-state/snapshots/index.md): Optimize event-sourced aggregate loading with periodic checkpoints.

### React to Changes

- [Consuming State Changes](https://docs.proteanhq.com/dev/guides/consume-state/index.md): React to state changes through handlers, projections, and subscribers.
- [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md): Consume events to sync state or trigger side effects.
- [Process Managers](https://docs.proteanhq.com/dev/guides/consume-state/process-managers/index.md): Coordinate multi-step processes across aggregates with stateful, event-sourced coordination.
- [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md): Create read-optimized views built from events.
- [Projectors](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md): Define event handlers that maintain projections.
- [Query Handlers](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/index.md): Process queries and return results from projections.
- [Subscribers](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md): Consume messages from external brokers.
- [CloudEvents Interoperability](https://docs.proteanhq.com/dev/guides/consume-state/cloudevents/index.md): Serialize events to CloudEvents v1.0 for external systems, and consume CloudEvents from external sources.
- [Stream Categories](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md): How messages are organized and routed.
- [Event Upcasting](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md): Transforming old event schemas to match the current version during replay.
- [Evolving Events Over Time](https://docs.proteanhq.com/dev/guides/evolving-events/index.md): The full event-evolution workflow: add fields, rename with `renamed_from`, deprecate/supersede, upcast, and check compatibility.

### Run in Production

- [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md): Configure Protean through domain.toml and environment variables.
- [FastAPI Integration](https://docs.proteanhq.com/dev/guides/fastapi/index.md): Domain context middleware, exception handlers, and best practices for using Protean with FastAPI.
- [HTTP wide events](https://docs.proteanhq.com/dev/guides/fastapi/http-wide-events/index.md): One wide event per HTTP request via `DomainContextMiddleware`, correlation with domain-layer wide events, `[logging.http]` configuration.
- [Endpoint Tests](https://docs.proteanhq.com/dev/guides/fastapi/testing-endpoints/index.md): Test that FastAPI endpoints dispatch the right command and return the right response.

**Observability**

- [Logging](https://docs.proteanhq.com/dev/guides/server/logging/index.md): Configure structured logging, enrich wide events with business context, tail sampling, security events, disable auto-configuration.
- [Logging Reference](https://docs.proteanhq.com/dev/reference/logging/index.md): Every `[logging]` key, every framework logger, every structured event and its fields.
- [Logging Concepts](https://docs.proteanhq.com/dev/concepts/observability/logging/index.md): Wide events, query-oriented field design, the two-layer HTTP + domain split, tail sampling, high-cardinality backends, redaction as a pipeline stage.
- [Monitoring](https://docs.proteanhq.com/dev/guides/server/monitoring/index.md): Use the Observatory for a dashboard, REST API, event stream, and Prometheus metrics.

**Server**

- [Server Overview](https://docs.proteanhq.com/dev/concepts/async-processing/index.md): Asynchronous message processing engine for events, commands, and external messages.
- [Engine Architecture](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md): Core async processing, managing subscriptions and lifecycle.
- [Subscriptions](https://docs.proteanhq.com/dev/concepts/async-processing/subscriptions/index.md): Connect handlers to message sources.
- [Server Reference](https://docs.proteanhq.com/dev/reference/server/index.md): Configuration and operational reference for the async processing server.
- [Subscription Types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md): Stream and EventStore subscriptions for different use cases.
- [Subscription Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md): Flexible configuration with priority hierarchy.
- [Outbox Pattern](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md): Reliable message delivery via same-transaction storage.
- [Priority Lanes](https://docs.proteanhq.com/dev/concepts/async-processing/priority-lanes/index.md): Keep bulk operations from delaying production events with a separate backfill lane.
- [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md): Real-time tracing, the Observatory monitoring server, SSE streaming, and Prometheus metrics.
- [OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md): Distributed tracing, metrics, APM setup, and TraceParent propagation with OpenTelemetry.
- [Running the Server](https://docs.proteanhq.com/dev/guides/server/index.md): Start, configure, and operate the Protean server.
- [Production Deployment](https://docs.proteanhq.com/dev/guides/server/production-deployment/index.md): Process management, containers, scaling, and health checks for the server.
- [Harden the Server](https://docs.proteanhq.com/dev/guides/server/hardening/index.md): Raise pool limits, enable K8s health probes, run DLQ maintenance, pick subscription profiles, emit OTEL metrics, and shut down gracefully.
- [Tuning Subscriptions](https://docs.proteanhq.com/dev/guides/server/tuning-subscriptions/index.md): Pick a profile, override one setting, cap stream growth, use the circuit breaker, process events for one entity in order, and check consumer lag.
- [Using Priority Lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md): Enable priority lanes and route workloads through the backfill lane.
- [Server Hardening Reference](https://docs.proteanhq.com/dev/reference/server/hardening/index.md): Health endpoints, connection pools, circuit breaker, metrics, shutdown and optimistic locking settings, with links to the subscription and dead-letter queue options.
- [Sequential Processing by Partition Key](https://docs.proteanhq.com/dev/reference/server/sequential-by/index.md): Process events that share a partition key one at a time, in publish order.
- [Multi-Worker Mode](https://docs.proteanhq.com/dev/reference/server/supervisor/index.md): Run several Engine worker processes from one command with `--workers`.
- [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/index.md): Retry logic, dead letter queues, and recovery mechanisms for message processing failures.
- [Dead Letter Queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md): Discover, inspect, replay, and purge messages that failed after retries were exhausted.
- [Using the Outbox](https://docs.proteanhq.com/dev/guides/server/outbox/index.md): Reliably publish domain events via the outbox pattern; configuration, retries, cleanup.
- [Dispatching Published Events to External Brokers](https://docs.proteanhq.com/dev/guides/server/external-event-dispatch/index.md): Configure external brokers to deliver published events to other bounded contexts.

**Scaling and Operations**

- [Multi-Domain Applications](https://docs.proteanhq.com/dev/guides/multi-domain-applications/index.md): Structure an application with one `Domain` per bounded context.
- [Giving an Agent Domain Context](https://docs.proteanhq.com/dev/guides/giving-agents-domain-context/index.md): Give a coding agent your domain through the MCP server or generated files.

**CLI**

- [CLI Overview](https://docs.proteanhq.com/dev/reference/cli/index.md): The `protean` command-line interface for scaffolding and management.
- [`protean check`](https://docs.proteanhq.com/dev/reference/cli/check/index.md): Validate a domain and report architecture fitness diagnostics as rich, JSON, SARIF, or GitHub annotations.
- [`protean upgrade`](https://docs.proteanhq.com/dev/reference/cli/upgrade/index.md): Rewrite the old forms that it supports in place, or with `--check` list them and run a domain's upgrade-readiness checks.
- [CLI Conventions](https://docs.proteanhq.com/dev/reference/cli/conventions/index.md): The result envelope and exit codes that commands follow.
- [`protean verify`](https://docs.proteanhq.com/dev/reference/cli/verify/index.md): Run the init, check, and test stages in order and return one verdict.
- [Domain Discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md): Use `--domain` to load and initialize domains.
- [`protean new`](https://docs.proteanhq.com/dev/reference/cli/project/new/index.md): Initialize new projects.
- [`protean add`](https://docs.proteanhq.com/dev/reference/cli/project/add/index.md): Scaffold a new element slice, or preview its files with `--dry-run`.
- [Project Commands](https://docs.proteanhq.com/dev/reference/cli/project/index.md): Commands for creating, exploring, and working with projects.
- [`protean shell`](https://docs.proteanhq.com/dev/reference/cli/project/shell/index.md): Interactive shell with the domain pre-loaded.
- [`protean server`](https://docs.proteanhq.com/dev/reference/cli/runtime/server/index.md): Run the async background message processing server.
- [`protean mcp`](https://docs.proteanhq.com/dev/reference/cli/runtime/mcp/index.md): Run the MCP server that exposes framework tools to a coding agent.
- [`protean observatory`](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/index.md): Run the Observatory dashboard on its own port.
- [`protean subscriptions`](https://docs.proteanhq.com/dev/reference/cli/runtime/subscriptions/index.md): Show subscription lag and health for every handler.
- [`protean recover`](https://docs.proteanhq.com/dev/reference/cli/runtime/recover/index.md): Find and reset stale checkpoints after an event-store restore.
- [Runtime Commands](https://docs.proteanhq.com/dev/reference/cli/runtime/index.md): Commands for running and monitoring the async processing server.
- [`protean docs`](https://docs.proteanhq.com/dev/reference/cli/project/docs/index.md): Live preview server for documentation.
- [`protean dx`](https://docs.proteanhq.com/dev/reference/cli/project/dx/index.md): Write and maintain a project's agent-facing files (AGENTS.md, the CLAUDE.md bridge, `.mcp.json`, and the per-editor files for Cursor, Copilot, and opencode), version-coupled to the installed framework.
- [`protean test`](https://docs.proteanhq.com/dev/community/contributing/testing/index.md): Run Protean's framework test suite (development only).
- [`protean ir show`](https://docs.proteanhq.com/dev/reference/cli/ir/index.md): Display the domain's IR as JSON or a human-readable summary.
- [`protean schema`](https://docs.proteanhq.com/dev/reference/cli/schema/index.md): Generate and inspect JSON Schema files for data-carrying domain elements.
- [`protean snapshot`](https://docs.proteanhq.com/dev/reference/cli/data/snapshot/index.md): Create snapshots for event-sourced aggregates.
- [`protean projection`](https://docs.proteanhq.com/dev/reference/cli/data/projection/index.md): Rebuild projections by replaying events from the event store.
- [`protean events`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md): Inspect the event store: read streams, view stats, search events, trace aggregate history, and follow causal chains as a tree or flat table.
- [`protean eventstore`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/index.md): Run a read-only integrity check over the event store, reporting gaps, non-monotonic positions, duplicate ids, and snapshots ahead of their stream, print the SQL that creates the `sql` event store's tables, and delete the `sql` event store's events that snapshots cover and every subscription read.
- [`protean eventstore dlq`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore-dlq/index.md): List, inspect, replay, and purge event-store positions that exhausted their retries.
- [`protean db`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md): Set up, drop, truncate, and migrate database tables.
- [`protean dlq`](https://docs.proteanhq.com/dev/reference/cli/data/dlq/index.md): List, inspect, replay, and purge messages in broker dead letter queues.
- [`protean outbox`](https://docs.proteanhq.com/dev/reference/cli/data/outbox/index.md): Reconcile the outbox with the event store and release halted partition keys.
- [`protean idempotency`](https://docs.proteanhq.com/dev/reference/cli/data/idempotency/index.md): Prune consume-side idempotency markers.
- [Data Commands](https://docs.proteanhq.com/dev/reference/cli/data/index.md): Commands for managing databases, event stores, and data inspection.
- [Type Checking](https://docs.proteanhq.com/dev/reference/type-checking/index.md): What pyright and mypy check, and how to set up the optional mypy plugin.
- [Architecture Fitness Functions](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/index.md): Enforce DDD architectural decisions on every commit with `protean check`.
- [Fitness Function Catalog](https://docs.proteanhq.com/dev/reference/fitness-functions/index.md): Every diagnostic rule, its rationale, and its fix.
- [Init & Runtime Diagnostics](https://docs.proteanhq.com/dev/reference/init-diagnostics/index.md): The coded exceptions raised at init and by runtime accessors, each with its rationale and fix.
- [Exceptions](https://docs.proteanhq.com/dev/reference/exceptions/index.md): Every public exception, what raises it, and what to do about it.

### Test Your Application

- [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md): Detect breaking changes to your domain model with IR diffing, pre-commit hooks, and CI integration.
- [Testing Strategy](https://docs.proteanhq.com/dev/guides/testing/index.md): Layered testing approach with fast in-memory adapters.
- [Domain Model Tests](https://docs.proteanhq.com/dev/guides/testing/domain-model-tests/index.md): Unit tests for aggregates, entities, value objects, and invariants.
- [Application Tests](https://docs.proteanhq.com/dev/guides/testing/application-tests/index.md): Validate commands, handlers, and services.
- [Event Sourcing Tests](https://docs.proteanhq.com/dev/guides/testing/event-sourcing-tests/index.md): Fluent test DSL for event-sourced aggregates using `protean.testing.given`.
- [Integration Tests](https://docs.proteanhq.com/dev/guides/testing/integration-tests/index.md): Verify behavior with real infrastructure.
- [Test Query Shape](https://docs.proteanhq.com/dev/guides/testing/query-shape-tests/index.md): Assert query count and shape to catch query-cost regressions.
- [Fixtures and Patterns](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/index.md): Reusable pytest fixtures and conftest recipes.
- [Pytest Plugin Reference](https://docs.proteanhq.com/dev/reference/testing/pytest-plugin/index.md): `--protean-env`, `--update-snapshots`, and the registered markers.

### Write an Adapter

- [Write an Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/index.md): Add an adapter to Protean itself. The section has guides for event stores, caches, brokers and databases.
- [Write an Event-Store Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md): Implement `EventStorePort`, register the adapter, and run the event-store conformance suite.
- [Write a Cache Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/cache/index.md): Implement `CachePort`, register the adapter, and run the cache conformance suite.
- [Write a Broker Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/broker/index.md): Implement `BrokerPort`, register the adapter, and run the broker conformance suite.
- [Write a Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md): Implement the database Ports, register the adapter, and run the database conformance suite.

______________________________________________________________________

## Python API Reference

Auto-generated documentation from source code docstrings.

- [API Reference Overview](https://docs.proteanhq.com/dev/api/index.md): Landing page for the Python API reference.
- [Domain](https://docs.proteanhq.com/dev/api/domain/index.md): The central registry class.
- [Aggregate](https://docs.proteanhq.com/dev/api/aggregate/index.md): Aggregate root entity base class.
- [Entity](https://docs.proteanhq.com/dev/api/entity/index.md): Entity base class.
- [ValueObject](https://docs.proteanhq.com/dev/api/value-object/index.md): Immutable value object base class.
- [Messages](https://docs.proteanhq.com/dev/api/messages/index.md): Command, Event and Query.
- [Handlers](https://docs.proteanhq.com/dev/api/handlers/index.md): CommandHandler, EventHandler and QueryHandler.
- [Services](https://docs.proteanhq.com/dev/api/services/index.md): ApplicationService and DomainService.
- [Repository](https://docs.proteanhq.com/dev/api/repository/index.md): Repository base class.
- [UnitOfWork](https://docs.proteanhq.com/dev/api/unit-of-work/index.md): Transaction boundary.
- [QuerySet](https://docs.proteanhq.com/dev/api/queryset/index.md): Chainable query builder, and the `ResultSet` it returns.
- [DatabaseModel](https://docs.proteanhq.com/dev/api/database-model/index.md): Database model base class.
- [Read Models](https://docs.proteanhq.com/dev/api/read-models/index.md): Projection and Projector.
- [Event Processing](https://docs.proteanhq.com/dev/api/event-processing/index.md): Subscriber, ProcessManager and Upcaster.
- [Fields](https://docs.proteanhq.com/dev/api/fields/index.md): All field types and FieldSpec.
- [Ports](https://docs.proteanhq.com/dev/api/ports/index.md): Adapter interface contracts.
- [Exceptions API](https://docs.proteanhq.com/dev/api/exceptions/index.md): `ValidationError` and its messages.
- [Testing DSL](https://docs.proteanhq.com/dev/api/testing/index.md): Fluent test helpers for event-sourced aggregates, and `DomainFixture`.

______________________________________________________________________

## Core Concepts

Architectural theory and the building blocks of domain-driven systems.

- [Concepts](https://docs.proteanhq.com/dev/concepts/index.md): The foundational ideas, architectural patterns, design decisions, and internals behind Protean.
- [Comparisons](https://docs.proteanhq.com/dev/concepts/comparisons/index.md): How Protean compares with FastAPI and SQLAlchemy, Django, the `eventsourcing` library, KurrentDB, Axon Framework and Marten.

### Foundations

- [Foundations](https://docs.proteanhq.com/dev/concepts/foundations/index.md): The concepts that underpin Domain-Driven Design and Protean's approach to modeling.
- [Ubiquitous Language](https://docs.proteanhq.com/dev/concepts/foundations/ubiquitous-language/index.md): The shared vocabulary between domain experts and developers.
- [Bounded Contexts](https://docs.proteanhq.com/dev/concepts/foundations/bounded-contexts/index.md): Boundaries within which a domain model is defined and applicable.
- [Analysis Model](https://docs.proteanhq.com/dev/concepts/foundations/analysis-model/index.md): Bridging the gap between domain understanding and software implementation.
- [Identity](https://docs.proteanhq.com/dev/concepts/foundations/identity/index.md): The property that distinguishes one domain object from all others.
- [Invariants](https://docs.proteanhq.com/dev/concepts/foundations/invariants/index.md): Business rules that must always hold true within a domain concept.
- [Changing State](https://docs.proteanhq.com/dev/concepts/foundations/changing-state/index.md): Principles governing how state transitions occur in DDD.
- [Streams](https://docs.proteanhq.com/dev/concepts/foundations/streams/index.md): The primary unit of organization in evented systems.

### Architecture Patterns

- [Architecture Patterns](https://docs.proteanhq.com/dev/concepts/architecture/index.md): The three architectural approaches Protean supports, each building on the previous one.
- [Domain-Driven Design](https://docs.proteanhq.com/dev/concepts/architecture/ddd/index.md): The core DDD pattern, with a workflow diagram.
- [CQRS](https://docs.proteanhq.com/dev/concepts/architecture/cqrs/index.md): Separating read and write responsibilities.
- [Event Sourcing](https://docs.proteanhq.com/dev/concepts/architecture/event-sourcing/index.md): Deriving state from replaying event sequences.
- [Choosing an Aggregate's Storage](https://docs.proteanhq.com/dev/concepts/architecture/architecture-decision/index.md): When to event-source an aggregate and when to store its current state.

### Building Blocks

- [Domain Elements Overview](https://docs.proteanhq.com/dev/concepts/building-blocks/index.md): Tactical patterns organized into four layers.
- [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md): Clusters of objects treated as a single unit for data changes.
- [Entities](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md): Mutable objects with distinct identity.
- [Value Objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md): Immutable elements distinguished by properties.
- [Domain Services](https://docs.proteanhq.com/dev/concepts/building-blocks/domain-services/index.md): Domain logic that doesn't fit within aggregates.
- [Events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md): Immutable facts indicating state changes.
- [Commands](https://docs.proteanhq.com/dev/concepts/building-blocks/commands/index.md): Intentions to change system state.
- [Command Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/index.md): Process commands and execute domain logic.
- [Event Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/event-handlers/index.md): React to events with side effects and state synchronization.
- [Application Services](https://docs.proteanhq.com/dev/concepts/building-blocks/application-services/index.md): Coordinate use cases at the boundary between external world and domain.
- [Repositories](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md): Collection-oriented persistence abstraction for aggregates.
- [Subscribers](https://docs.proteanhq.com/dev/concepts/building-blocks/subscribers/index.md): Consume messages from external brokers.
- [Projections](https://docs.proteanhq.com/dev/concepts/building-blocks/projections/index.md): Read-optimized denormalized views.
- [Projectors](https://docs.proteanhq.com/dev/concepts/building-blocks/projectors/index.md): Specialized event handlers that maintain projections.
- [Queries](https://docs.proteanhq.com/dev/concepts/building-blocks/queries/index.md): Immutable, validated read intents targeting a projection.
- [Query Handlers](https://docs.proteanhq.com/dev/concepts/building-blocks/query-handlers/index.md): Process queries and return read-side results from projections.
- [Process Managers](https://docs.proteanhq.com/dev/concepts/building-blocks/process-managers/index.md): Stateful coordinators for multi-step processes across aggregates.

### Architecture Checks

- [Behavioral Analysis](https://docs.proteanhq.com/dev/concepts/protean-check/behavioral-analysis/index.md): How `protean check` reads method bodies through read-only layers over the parsed source.
- [`ADAPTER_CALL_IN_DOMAIN`](https://docs.proteanhq.com/dev/concepts/protean-check/rules/adapter-call-from-domain/index.md): A domain element method that calls a concrete adapter under `protean.adapters`.
- [`UNBOUNDED_INDEXED_STRING`](https://docs.proteanhq.com/dev/concepts/protean-check/rules/unbounded-indexed-string/index.md): An aggregate field that is both indexed and an unbounded string or `bytes` field.
- [`UNINDEXED_FILTER_PATH`](https://docs.proteanhq.com/dev/concepts/protean-check/rules/unindexed-filter-path/index.md): An aggregate field that a repository query filters on and no declared index covers.
- [`ENUM_COMPARED_WITH_RAW_VALUE`](https://docs.proteanhq.com/dev/concepts/protean-check/rules/enum-compared-with-raw-value/index.md): A method that compares an Enum field with a raw value, such as a text or an `int`.
- [`VALUE_OBJECT_ENTITY_MISMATCH`](https://docs.proteanhq.com/dev/concepts/protean-check/rules/value-object-entity-mismatch/index.md): A value object that lacks a field of the entity it is converted to, or declares a different type or limit for one.

______________________________________________________________________

## Adapters

Plug-in infrastructure that keeps your domain code free of technology dependencies.

- [Ports and Adapters](https://docs.proteanhq.com/dev/concepts/ports-and-adapters/index.md): Hexagonal Architecture in Protean.
- [Adapters Catalog](https://docs.proteanhq.com/dev/reference/adapters/index.md): Available database, broker, cache, and event store adapters.

### Database

- [Databases](https://docs.proteanhq.com/dev/reference/adapters/database/index.md): Overview of supported database adapters, capabilities, and adapter registry.
- [Memory](https://docs.proteanhq.com/dev/reference/adapters/database/memory/index.md): Default in-memory provider for development and testing.
- [SQLite](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/index.md): File-based relational provider using SQLAlchemy.
- [PostgreSQL](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/index.md): SQLAlchemy-based adapter for PostgreSQL.
- [MySQL](https://docs.proteanhq.com/dev/reference/adapters/database/mysql/index.md): SQLAlchemy and PyMySQL adapter for MySQL and MariaDB.
- [MSSQL](https://docs.proteanhq.com/dev/reference/adapters/database/mssql/index.md): SQLAlchemy and pyodbc adapter for Microsoft SQL Server.
- [Elasticsearch](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/index.md): Document store adapter for search and analytics.

### Brokers

- [Broker Overview](https://docs.proteanhq.com/dev/reference/adapters/broker/index.md): Unified interface for message broker implementations.
- [Inline Broker](https://docs.proteanhq.com/dev/reference/adapters/broker/inline/index.md): Synchronous in-memory broker for development and testing.
- [Redis Streams](https://docs.proteanhq.com/dev/reference/adapters/broker/redis/index.md): Durable ordered messaging with consumer groups.
- [Broker Partitioning Contract](https://docs.proteanhq.com/dev/reference/adapters/broker/partitioning/index.md): The port contract an adapter implements to support `sequential_by`: partition discovery and fenced ownership leases, plus the separate stream retention contract.
- [Redis PubSub](https://docs.proteanhq.com/dev/reference/adapters/broker/redis-pubsub/index.md): Redis Lists-based queuing with consumer groups.

### Caches

- [Cache Overview](https://docs.proteanhq.com/dev/reference/adapters/cache/index.md): Cache port interface, available providers, and configuration.
- [Redis Cache](https://docs.proteanhq.com/dev/reference/adapters/cache/redis/index.md): Persistent distributed cache with TTL support.

### Event Stores

- [Event Store Overview](https://docs.proteanhq.com/dev/reference/adapters/eventstore/index.md): Event store port, core operations, temporal queries, and causation tracing.
- [MessageDB](https://docs.proteanhq.com/dev/reference/adapters/eventstore/message-db/index.md): MessageDB event store adapter.
- [SQL event store](https://docs.proteanhq.com/dev/reference/adapters/eventstore/sql/index.md): Event store on a SQLite file or a PostgreSQL database.

______________________________________________________________________

## Patterns & Recipes

In-depth guides for recurring patterns in domain-driven applications. These span multiple domain elements and represent good practices that Protean supports but does not enforce.

- [Patterns](https://docs.proteanhq.com/dev/patterns/index.md): Recurring design problems, what to do about each, and when the guidance does not apply.

### Aggregate Design

- [Design Small Aggregates](https://docs.proteanhq.com/dev/patterns/design-small-aggregates/index.md): Draw boundaries around consistency requirements, not data relationships.
- [One Aggregate Per Transaction](https://docs.proteanhq.com/dev/patterns/one-aggregate-per-transaction/index.md): Modify one aggregate per handler; use events for cross-aggregate side effects.
- [Optimistic Concurrency as a Design Tool](https://docs.proteanhq.com/dev/patterns/optimistic-concurrency-as-design-tool/index.md): Classify version conflicts by business meaning: last-writer-wins, business rejection, or conditional merge.
- [Designing for Concurrent Event Processing](https://docs.proteanhq.com/dev/patterns/designing-for-concurrent-event-processing/index.md): Prevent race conditions when multiple handlers process events for the same aggregate concurrently.
- [Encapsulate State Changes](https://docs.proteanhq.com/dev/patterns/encapsulate-state-changes/index.md): Express every state change as a named method capturing business intent.
- [Replace Primitives with Value Objects](https://docs.proteanhq.com/dev/patterns/replace-primitives-with-value-objects/index.md): Extract strings and numbers into value objects with format rules and operations.
- [Factory Methods for Aggregate Creation](https://docs.proteanhq.com/dev/patterns/factory-methods-for-aggregate-creation/index.md): Encapsulate complex construction in factory classmethods on the aggregate or standalone factory classes.
- [Model Aggregate Lifecycle as a State Machine](https://docs.proteanhq.com/dev/patterns/aggregate-state-machines/index.md): Define explicit lifecycle states and guarded transition methods to enforce valid state changes.

### Event-Driven Patterns

- [Design Events for Consumers](https://docs.proteanhq.com/dev/patterns/design-events-for-consumers/index.md): Events carry enough context for consumers to act independently.
- [Idempotent Event Handlers](https://docs.proteanhq.com/dev/patterns/idempotent-event-handlers/index.md): Produce the same result whether an event is processed once or many times.
- [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md): Evolve event schemas without breaking consumers or the event store.
- [Command Idempotency](https://docs.proteanhq.com/dev/patterns/command-idempotency/index.md): Ensure processing the same command twice produces the same effect.
- [Calling External Systems from Handlers](https://docs.proteanhq.com/dev/patterns/calling-external-systems-from-handlers/index.md): A handler method persists or calls out, never both; split them, chain the call to an event, and apply a multi-facet sync in one command handler method.
- [Coordinating Long-Running Processes](https://docs.proteanhq.com/dev/patterns/coordinating-long-running-processes/index.md): Use a process manager to coordinate multi-step workflows across aggregates, with idempotent handlers, compensation, and timeout strategies.
- [Message Tracing in Event-Driven Systems](https://docs.proteanhq.com/dev/patterns/message-tracing/index.md): Correlation and causation IDs for end-to-end traceability across commands and events.
- [Enrich Messages with Cross-Cutting Metadata](https://docs.proteanhq.com/dev/patterns/message-enrichment/index.md): Inject tenant IDs, user context, and request trace IDs into events and commands via enrichment hooks, keeping the domain model clean.
- [Multi-Tenancy in Event-Driven Systems](https://docs.proteanhq.com/dev/patterns/multi-tenancy/index.md): Row-level tenant isolation using enrichers, `metadata.extensions`, and automatic context propagation through async processing.
- [CloudEvents as a Boundary Contract](https://docs.proteanhq.com/dev/patterns/cloudevents-interoperability/index.md): Serialize Protean events to the CloudEvents v1.0 standard at system boundaries; use `to_cloudevent()` and `from_cloudevent()` as an anti-corruption layer for interoperability.

### Architecture & Quality

- [Organize by Domain Concept](https://docs.proteanhq.com/dev/patterns/organize-by-domain-concept/index.md): The folder tree owns domain concepts; the framework carries layer metadata. Organize by aggregate, colocate capabilities, separate projections.
- [Index Aggregates for Query Paths](https://docs.proteanhq.com/dev/patterns/index-aggregates-for-query-paths/index.md): Declare indexes for the query paths an aggregate actually has; match composite order to filter-then-sort; keep hot-set indexes small with partial indexes.
- [Validation Layering](https://docs.proteanhq.com/dev/patterns/validation-layering/index.md): Different validation belongs at different layers: fields, value objects, invariants, handlers.
- [Model Reference Data as Domain Concepts](https://docs.proteanhq.com/dev/patterns/model-reference-data/index.md): Avoid the One True Lookup Table; model each kind as an enumeration value object or an aggregate keyed by its natural code.
- [Track Audit and Lifecycle Fields](https://docs.proteanhq.com/dev/patterns/track-audit-fields/index.md): Stamp `created_at`/`updated_at` and `created_by`/`updated_by` via an abstract base with `timestamp(on="create")` and `timestamp(on="save")` fields and a pre-persist enricher, instead of hand-writing them in every mutator.
- [Thin Handlers, Rich Domain](https://docs.proteanhq.com/dev/patterns/thin-handlers-rich-domain/index.md): Handlers orchestrate; aggregates and domain services contain all logic.
- [Choose Between Application Services and Command Handlers](https://docs.proteanhq.com/dev/patterns/application-service-vs-command-handler/index.md): Decision tree for choosing synchronous application services vs async command handlers.
- [Design Projection Granularity Around Consumer Needs](https://docs.proteanhq.com/dev/patterns/projection-granularity/index.md): Shape projections around UI views and API resources, not domain entities or endpoints.
- [Treat Projection Rebuilds as a Deployment Strategy](https://docs.proteanhq.com/dev/patterns/projection-rebuilds-as-deployment/index.md): Rebuild projections from the event store instead of migrating database schemas.
- [Bridge the Eventual Consistency Gap in User Interfaces](https://docs.proteanhq.com/dev/patterns/eventual-consistency-in-uis/index.md): Three strategies (optimistic UI, write-side result, version polling) to handle the CQRS read/write delay.
- [Testing Domain Logic in Isolation](https://docs.proteanhq.com/dev/patterns/testing-domain-logic-in-isolation/index.md): Test aggregates and value objects directly, without infrastructure.

### Identity & Communication

- [Creating Identities Early](https://docs.proteanhq.com/dev/patterns/creating-identities-early/index.md): Generate aggregate identities at creation, not at the database.
- [Connecting Concepts Across Bounded Contexts](https://docs.proteanhq.com/dev/patterns/connect-concepts-across-domains/index.md): Synchronize the same real-world concept across multiple contexts.
- [Consuming Events from Other Domains](https://docs.proteanhq.com/dev/patterns/consuming-events-from-other-domains/index.md): Subscribers as anti-corruption layers for external events.
- [Sharing Event Classes Across Domains](https://docs.proteanhq.com/dev/patterns/sharing-event-classes-across-domains/index.md): Share schemas, not code; use contract tests for compatibility.
- [Use Fact Events as Cross-Context Integration Contracts](https://docs.proteanhq.com/dev/patterns/fact-events-as-integration-contracts/index.md): Publish full aggregate snapshots for external consumers instead of forcing them to reconstruct state from granular deltas.
- [Publishing Events to External Brokers](https://docs.proteanhq.com/dev/patterns/publishing-events-to-external-brokers/index.md): Deliver published events to external brokers via the outbox with independent retry, failure isolation, and stripped metadata envelopes.

### Testing & Infrastructure

- [Dual-Mode Testing with Memory and Real Adapters](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md): Run the same tests against in-memory adapters or real infrastructure with `--protean-env`.
- [Test Event-Driven Flows End-to-End](https://docs.proteanhq.com/dev/patterns/testing-event-driven-flows/index.md): Three testing levels for event chains: domain model tests, application tests with sync processing, and integration tests with the async engine.
- [Setting Up and Tearing Down Databases for Tests](https://docs.proteanhq.com/dev/patterns/setting-up-and-tearing-down-database-for-tests/index.md): Set up and tear down the database schema separately from test data, for fast, isolated integration tests.

### Operations

- [Running Data Migrations with Priority Lanes](https://docs.proteanhq.com/dev/patterns/running-data-migrations-with-priority-lanes/index.md): Route migration events to a separate backfill lane so they do not block production event processing.
- [Moving Between Event Stores](https://docs.proteanhq.com/dev/patterns/moving-between-event-stores/index.md): Copy events and commands to a new event store at the same stream positions, and move each subscription to the end of the new store.
- [Classify and Handle Async Processing Errors](https://docs.proteanhq.com/dev/patterns/classify-async-processing-errors/index.md): Override `handle_error()` to classify failures as transient, data, or logic errors and route each to the right recovery path.
- [Expiring Stale Commands](https://docs.proteanhq.com/dev/patterns/expiring-stale-commands/index.md): Give a command a deadline so a handler skips it once the intent has lapsed.
- [Temporal Queries for Audit, Debugging, and Compliance](https://docs.proteanhq.com/dev/patterns/temporal-queries/index.md): Use `at_version` and `as_of` on event-sourced repositories for compliance audits, incident investigation, and customer support.

______________________________________________________________________

## Internals

Design reasoning and internal architecture for contributors and advanced users.

- [Internals Overview](https://docs.proteanhq.com/dev/concepts/internals/index.md): The design reasoning behind Protean's internal architecture.
- [Field System](https://docs.proteanhq.com/dev/concepts/internals/field-system/index.md): How FieldSpec translates domain vocabulary to Pydantic, and why three definition styles are supported.
- [Shadow Fields](https://docs.proteanhq.com/dev/concepts/internals/shadow-fields/index.md): How ValueObject and Reference fields map to flat database columns through shadow fields.
- [QuerySet internals](https://docs.proteanhq.com/dev/concepts/internals/query-system/index.md): How the Repository → QuerySet → DAO service → adapter DAO chain works, Q object expression trees, lookup resolution, and lazy evaluation.
- [Event Sourcing](https://docs.proteanhq.com/dev/concepts/internals/event-sourcing/index.md): How `raise_()` invokes `@apply` handlers, aggregate reconstitution, version tracking, and causation chain traversal algorithms.
- [Event Upcasting](https://docs.proteanhq.com/dev/concepts/internals/event-upcasting/index.md): How old event payloads are transparently transformed to the current schema during deserialization.
- [Intermediate Representation](https://docs.proteanhq.com/dev/concepts/internals/ir/index.md): What the IR records about a domain model, what it leaves out, and why.

______________________________________________________________________

## Migration

- [Compatibility Reference](https://docs.proteanhq.com/dev/reference/compatibility/index.md): Breaking change rules, deprecation lifecycle, and config.toml reference.
- [IR Specification](https://docs.proteanhq.com/dev/reference/ir-specification/index.md): Every key of the IR document, the rules for tools that read it, and its JSON Schema.
- [Migration Guides](https://docs.proteanhq.com/dev/reference/migration/index.md): Guides for upgrading between Protean versions.
- [Migrating to 0.19](https://docs.proteanhq.com/dev/reference/migration/v0-19/index.md): Upgrade guide for the 0.19 release. Lists each change that may need action, from the Python 3.12 requirement to outbox and schema changes.
- [Migrating to 0.18](https://docs.proteanhq.com/dev/reference/migration/v0-18/index.md): Upgrade guide for the 0.18 release. Covers the smaller default dependency set: the web/observatory stack, the shell, and the scaffolder now need an install extra.
- [Migrating to 0.17](https://docs.proteanhq.com/dev/reference/migration/v0-17/index.md): Upgrade guide for the 0.17 API-consolidation release. Covers the `event_sourced` option rename, the internalized `is_fact_event` option, and the email subsystem deprecation.
- [Migrating to 0.16](https://docs.proteanhq.com/dev/reference/migration/v0-16/index.md): Upgrade guide for the 0.16 stability release. Covers the outbox column-bounds structural change and its per-backend `ALTER TABLE` recipes.
- [Migrating to 0.15](https://docs.proteanhq.com/dev/reference/migration/v0-15/index.md): Upgrade guide for the Pydantic v2 foundation release. Covers breaking changes, field style migration, and new features.

______________________________________________________________________

## Reference

- [Reference Overview](https://docs.proteanhq.com/dev/reference/index.md): Lookup documentation for options, field types, CLI commands, adapter settings, and API details.
- [Glossary](https://docs.proteanhq.com/dev/glossary/index.md): Definitions of key terms.
- [Philosophy & Design Principles](https://docs.proteanhq.com/dev/concepts/philosophy/index.md): The convictions that guide Protean's design.
- [The Always-Valid Domain](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/index.md): How four validation layers guarantee domain objects are never invalid.
- [Applicability Charter](https://docs.proteanhq.com/dev/reference/applicability/index.md): What Protean is a good fit for, and the shapes of systems it is not, with the reason in each case.
- [Consistency & Delivery Guarantees](https://docs.proteanhq.com/dev/reference/guarantees/index.md): The ordering, delivery, consistency, and isolation guarantees of each port and adapter. Conformance and property tests cite this contract.
- [Versioning Policy](https://docs.proteanhq.com/dev/reference/versioning-policy/index.md): What a version number promises: code that runs warning-free on 1.N runs unmodified on 1.N+1.
- [Stable Surface](https://docs.proteanhq.com/dev/reference/stable-surface/index.md): Which imports, options, config keys, and commands the compatibility contract covers, tier by tier.
- [Security Considerations](https://docs.proteanhq.com/dev/reference/security/index.md): What the framework does about security, what it leaves to you, and the settings that affect it.
- [Troubleshooting](https://docs.proteanhq.com/dev/reference/troubleshooting/index.md): Common problems and how to debug each one.
- [Why Protean?](https://docs.proteanhq.com/dev/why-protean/index.md): Four capabilities that set Protean apart: domain compiler, always-valid domain, progressive architecture, infrastructure portability.

______________________________________________________________________

## Testing

- [Testing Reference](https://docs.proteanhq.com/dev/reference/testing/index.md): Testing tools and plugins.
- [Pytest Plugin](https://docs.proteanhq.com/dev/reference/testing/pytest-plugin/index.md): Protean's pytest integration and fixtures.
- [Adapter Conformance Testing](https://docs.proteanhq.com/dev/reference/testing/conformance/index.md): Verify that custom adapters correctly implement their declared capabilities using the `protean test test-adapter` CLI and pytest plugin.

______________________________________________________________________

## Community

- [Community](https://docs.proteanhq.com/dev/community/index.md): Get help and connect with other Protean users.
- [Development Setup](https://docs.proteanhq.com/dev/community/contributing/setup/index.md): Set up Protean locally for contributing.
- [Testing Protean](https://docs.proteanhq.com/dev/community/contributing/testing/index.md): Test strategy, fixtures, and running the suite.
- [Writing Docstrings and Comments](https://docs.proteanhq.com/dev/community/contributing/docstrings/index.md): When Protean code gets a docstring or a comment, how each reads, and the ruff rules that check them.
- [Mutation Testing](https://docs.proteanhq.com/dev/community/contributing/mutation-testing/index.md): Find under-asserted code paths with `make mutation` and close them with new tests.
- [Adding Telemetry](https://docs.proteanhq.com/dev/community/contributing/telemetry/index.md): Conventions for adding a span or a metric to the framework.
