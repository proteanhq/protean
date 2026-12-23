# How Do I...?

A task-oriented index into the Protean documentation. Find the guide you
need by what you're trying to accomplish.

## Get Started

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Decide whether Protean is a good fit for my system | [Applicability Charter](./reference/applicability.md) |
| Install Protean and its extras                  | [Installation](./guides/getting-started/installation.md) |
| Compare Protean with FastAPI, Django, `eventsourcing`, KurrentDB, Axon or Marten | [Comparisons](./concepts/comparisons.md) |
| See Protean working in under 20 lines           | [Hello, Protean!](./guides/getting-started/hello.md) |
| Build a full domain in 5 minutes                | [Quickstart](./guides/getting-started/quickstart.md) |
| Follow a guided tutorial from scratch           | [Tutorial](./guides/getting-started/tutorial/index.md) |
| Build an event-sourced application step by step | [Fidelis tutorial](./guides/getting-started/es-tutorial/index.md) |

## Model My Domain

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Define a root entity with business logic        | [Aggregates](./guides/domain-definition/aggregates.md) |
| Add a child object with identity to an aggregate | [Entities](./guides/domain-definition/entities.md) |
| Create an immutable descriptive value (Money, Email, Address) | [Value Objects](./guides/domain-definition/value-objects.md) |
| Create a copy of a value object with some fields changed | [Replacing Fields](./guides/domain-definition/value-objects.md#replacing-fields) |
| Auto-generate a value object from an entity's fields | [Projecting Entities into Value Objects](./guides/domain-definition/value-objects.md#projecting-entities-into-value-objects) |
| Convert a value object back into an entity instance | [Constructing from Value Objects](./guides/domain-definition/entities.md#constructing-from-value-objects) |
| Choose between an entity and a value object     | [Choosing Element Types](./concepts/building-blocks/choosing-element-types.md) |
| Model lookup or reference data (currencies, statuses, countries) | [Model Reference Data as Domain Concepts](./patterns/model-reference-data.md) |
| Track created/updated timestamps and audit users (`created_by`/`updated_by`) | [Track Audit and Lifecycle Fields](./patterns/track-audit-fields.md) |
| Connect entities with relationships             | [Relationships](./guides/domain-definition/relationships.md) |
| Add typed attributes to domain objects          | [Fields](./guides/domain-definition/fields.md) |
| Choose between field definition styles          | [Defining Fields](./reference/fields/defining-fields.md) |
| Configure how aggregate IDs are generated       | [Identity](./guides/domain-definition/identity.md) |
| Use integer or native UUID identifiers          | [Identity: Change the identity type](./guides/domain-definition/identity.md#change-the-identity-type) |
| Mint custom identifiers (epoch, prefixed, snowflake) | [Identity: Use a custom identity function](./guides/domain-definition/identity.md#use-a-custom-identity-function) |
| Accept user-supplied identifiers (email, SKU, tax ID) | [Identity: Accept identities from the outside](./guides/domain-definition/identity.md#accept-identities-from-the-outside) |
| Define a domain event                           | [Events](./guides/domain-definition/events.md) |
| Understand field arguments and options          | [Arguments](./reference/fields/arguments.md) |
| Use simple scalar fields (String, Integer...)   | [Simple Fields](./reference/fields/simple-fields.md) |
| Use container fields (List, Dict)               | [Container Fields](./reference/fields/container-fields.md) |
| Use association fields (HasOne, HasMany, Reference) | [Association Fields](./reference/fields/association-fields.md) |
| Declare an index on an aggregate or entity      | [Declaring Indexes](./guides/domain-definition/indexes.md) |
| Speed up a query that filters or sorts          | [Declaring Indexes](./guides/domain-definition/indexes.md) |
| Add a unique, composite, or partial index       | [Declaring Indexes](./guides/domain-definition/indexes.md) |

## Add Business Rules

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Understand how Protean keeps domain objects always valid | [The Always-Valid Domain](./concepts/philosophy/always-valid.md) |
| Validate field values                           | [Validations](./guides/domain-behavior/validations.md) |
| Enforce business invariants                     | [Invariants](./guides/domain-behavior/invariants.md) |
| Change aggregate state safely                   | [Aggregate Mutation](./guides/domain-behavior/aggregate-mutation.md) |
| Enforce allowed state transitions on a field    | [Status Transitions](./guides/domain-behavior/status-transitions.md) |
| Raise domain events from an aggregate           | [Raising Events](./guides/domain-behavior/raising-events.md) |
| Trace the full causal chain of commands and events | [Correlation and Causation IDs](./guides/observability/correlation-and-causation.md) |
| Inject tenant, user, or request context into every event and command | [Message Enrichment](./patterns/message-enrichment.md) |
| Implement multi-tenancy in an event-driven system | [Multi-Tenancy](./patterns/multi-tenancy.md) |
| Isolate data by tenant with row-level filtering | [Multi-Tenancy](./patterns/multi-tenancy.md) |
| Coordinate logic across multiple aggregates     | [Domain Services](./guides/domain-behavior/domain-services.md) |
| Handle domain exceptions in endpoints and handlers | [Error Handling](./guides/domain-behavior/error-handling.md) |
| Look up what raises an exception and what to do | [Exceptions](./reference/exceptions.md) |
| Model an aggregate's lifecycle as a state machine | [Aggregate State Machines](./patterns/aggregate-state-machines.md) |

## Handle Requests and Change State

| I want to...                                    | Guide | Pathway |
|-------------------------------------------------|-------|---------|
| Handle a user request synchronously             | [Application Services](./guides/change-state/application-services.md) | DDD |
| Define a command representing user intent       | [Commands](./guides/change-state/commands.md) | CQRS, ES |
| Process a command and update an aggregate       | [Command Handlers](./guides/change-state/command-handlers.md) | CQRS, ES |
| Choose between an application service and a command handler | [Application Service vs Command Handler](./patterns/application-service-vs-command-handler.md) | All |
| Save an aggregate to the database               | [Persist Aggregates](./guides/change-state/persist-aggregates.md) | All |
| Load an aggregate by ID or query                | [Retrieve Aggregates](./guides/change-state/retrieve-aggregates.md) | All |
| Load an aggregate at a specific version or time | [Temporal Queries](./guides/change-state/temporal-queries.md) | ES |
| Expose historical state for audit or compliance | [Temporal Queries Pattern](./patterns/temporal-queries.md) | ES |
| Define a custom repository with domain queries  | [Repositories](./guides/change-state/repositories.md) | All |
| Query aggregates with complex filters            | [Retrieve Aggregates](./guides/change-state/retrieve-aggregates.md) | All |
| Paginate query results                           | [Retrieve Aggregates](./guides/change-state/retrieve-aggregates.md) | All |
| Count matching records without loading them      | [Retrieve Aggregates](./guides/change-state/retrieve-aggregates.md#counting-matches) | All |
| Use Q objects for AND/OR/NOT queries             | [Retrieve Aggregates](./guides/change-state/retrieve-aggregates.md) | All |
| Perform bulk updates or deletes                  | [Retrieve Aggregates](./guides/change-state/retrieve-aggregates.md) | All |
| Manage transactions                             | [Unit of Work](./guides/change-state/unit-of-work.md) | All |
| Override the database schema for an aggregate   | [Custom Database Models](./guides/change-state/database-models.md) | All |
| Configure an event store for event sourcing     | [Event Store Setup](./guides/change-state/event-store-setup.md) | ES |
| Optimize aggregate loading with snapshots       | [Snapshots](./guides/change-state/snapshots.md) | ES |
| Handle version conflicts (optimistic concurrency) | [Optimistic Concurrency as a Design Tool](./patterns/optimistic-concurrency-as-design-tool.md) | All |
| Prevent race conditions in concurrent event handlers | [Designing for Concurrent Event Processing](./patterns/designing-for-concurrent-event-processing.md) | All |
| Configure or disable version conflict auto-retry | [Error Handling](./guides/server/error-handling.md#version-conflict-auto-retry) | All |

## React to State Changes

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Run side effects when an event fires            | [Event Handlers](./guides/consume-state/event-handlers.md) |
| Call an external system from a handler without holding the transaction | [Calling External Systems from Handlers](./patterns/calling-external-systems-from-handlers.md) |
| Coordinate a multi-step process across aggregates | [Process Managers](./guides/consume-state/process-managers.md) |
| Correlate events to a running process           | [Process Managers](./guides/consume-state/process-managers.md) |
| Design a PM for production (idempotency, compensation, timeouts) | [Coordinating Long-Running Processes](./patterns/coordinating-long-running-processes.md) |
| Build a read-optimized view from events         | [Projections](./guides/consume-state/projections.md) |
| Decide how many projections to create and what each should contain | [Projection Granularity](./patterns/projection-granularity.md) |
| Handle the delay between writing and reading in CQRS | [Eventual Consistency in UIs](./patterns/eventual-consistency-in-uis.md) |
| Define an event handler that maintains a projection | [Projectors](./guides/consume-state/projectors.md) |
| Process a query and return results              | [Query Handlers](./guides/consume-state/query-handlers.md) |
| Dispatch a named read intent                    | [Query Handlers](./guides/consume-state/query-handlers.md) |
| Treat projection rebuilds as a deployment operation | [Projection Rebuilds as Deployment](./patterns/projection-rebuilds-as-deployment.md) |
| Rebuild a projection from historical events     | [`protean projection rebuild`](./reference/cli/data/projection.md) |
| Check whether a projection is up to date (staleness, lag) | [`protean projection status`](./reference/cli/data/projection.md#protean-projection-status) |
| Listen to messages from an external broker      | [Subscribers](./guides/consume-state/subscribers.md) |
| Use fact events for cross-context integration   | [Fact Events as Integration Contracts](./patterns/fact-events-as-integration-contracts.md) |
| Publish events to external brokers for other bounded contexts | [External Event Dispatch](./guides/server/external-event-dispatch.md) |
| Follow the causal chain of a business operation | [Correlation and Causation IDs](./guides/observability/correlation-and-causation.md) |
| Traverse causation chains programmatically      | [Correlation and Causation IDs](./guides/observability/correlation-and-causation.md#traversing-the-chain-programmatically) |
| Serialize events to CloudEvents v1.0 for external systems | [CloudEvents Interoperability](./guides/consume-state/cloudevents.md) |
| Consume CloudEvents from external systems       | [CloudEvents Interoperability](./guides/consume-state/cloudevents.md#consuming-cloudevents) |

## Set Up and Configure

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Register domain elements                        | [Register Elements](./guides/compose-a-domain/register-elements.md) |
| Initialize and activate a domain                | [Initialize Domain](./guides/compose-a-domain/initialize-domain.md) |
| Configure for production with environment overlays | [Configure for Production](./guides/compose-a-domain/production-configuration.md) |
| Change database tables with migrations, from the dev box to production | [Run Schema Migrations](./guides/compose-a-domain/schema-migrations.md) |
| Choose a database, broker, cache, or event store adapter | [Choosing Adapters](./guides/compose-a-domain/choosing-adapters.md) |
| Configure databases, brokers, and caches        | [Configuration](./reference/configuration/index.md) |
| Understand identity and ID generation           | [Identity](./guides/domain-definition/identity.md) |
| Look up all identity configuration options      | [Identity Reference](./reference/domain-elements/identity.md) |
| Understand stream categories                    | [Stream Categories](./concepts/async-processing/stream-categories.md) |
| Activate a domain for use                       | [Activate Domain](./guides/compose-a-domain/activate-domain.md) |
| Understand element bases and class keywords     | [Element Bases](./reference/domain-elements/element-bases.md) |
| Decide when to compose vs. initialize           | [When to Compose](./guides/compose-a-domain/when-to-compose.md) |
| Understand the object model and element options | [Object Model](./reference/domain-elements/object-model.md) |

## Integrate with FastAPI

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Push domain context per HTTP request            | [FastAPI Integration](./guides/fastapi/index.md) |
| Map URL prefixes to different domains           | [FastAPI Integration](./guides/fastapi/index.md#domain-context-middleware) |
| Map Protean exceptions to HTTP error responses  | [FastAPI Integration](./guides/fastapi/index.md#exception-handlers) |
| Use a custom resolver for domain routing        | [FastAPI Integration](./guides/fastapi/index.md#custom-resolver) |

## Run in Production

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Process events and commands asynchronously      | [Server](./concepts/async-processing/index.md) |
| Know what ordering, delivery, and consistency each adapter guarantees | [Consistency & Delivery Guarantees](./reference/guarantees.md) |
| Understand subscriptions and event processing   | [Subscriptions](./concepts/async-processing/subscriptions.md) |
| Use the outbox pattern for reliable messaging   | [Using the Outbox](./guides/server/outbox.md) |
| Configure outbox retries, retention, and cleanup | [Using the Outbox](./guides/server/outbox.md#configure-retries) |
| Reduce idle outbox polling with adaptive backoff | [Using the Outbox](./guides/server/outbox.md#reduce-idle-polling) |
| Investigate abandoned outbox messages           | [Using the Outbox](./guides/server/outbox.md#investigate-abandoned-messages) |
| Understand the outbox pattern conceptually      | [Outbox Pattern](./concepts/async-processing/outbox.md) |
| Dispatch published events to external brokers   | [External Event Dispatch](./guides/server/external-event-dispatch.md) |
| Understand how correlation IDs propagate end-to-end | [Correlation and Causation IDs](./guides/observability/correlation-and-causation.md) |
| Inject correlation IDs into logs automatically  | [Correlation and Causation IDs](./guides/observability/correlation-and-causation.md#structured-logging-setup) |
| Pass a correlation ID from an API gateway       | [Correlation and Causation IDs](./guides/observability/correlation-and-causation.md#passing-correlation-ids-from-external-callers) |
| Preserve correlation chains across services     | [Correlation and Causation IDs](./guides/observability/correlation-and-causation.md#service-boundary-handling) |
| Configure logging                               | [Logging](./guides/server/logging.md#configure-via-domaintoml) |
| Override the log level or format from the CLI    | [Logging](./guides/server/logging.md#override-from-the-cli) |
| Parse JSON logs                                 | [Logging](./guides/server/logging.md#quick-start) |
| Enrich wide events with business context        | [Logging](./guides/server/logging.md#enrich-wide-events-with-business-context) |
| Redact sensitive fields from logs               | [Logging Reference](./reference/logging.md#redaction) |
| Tail the access log                             | [Logging Reference](./reference/logging.md#proteanaccess) |
| Sample wide events at scale                     | [Logging](./guides/server/logging.md#control-wide-event-volume-with-tail-sampling) |
| Emit a security event for SIEM                  | [Logging](./guides/server/logging.md#emit-a-security-event) |
| Log one wide event per HTTP request             | [HTTP wide events](./guides/fastapi/http-wide-events.md) |
| Correlate HTTP and domain wide events           | [HTTP wide events](./guides/fastapi/http-wide-events.md#correlate-http-and-domain-events) |
| Exclude health checks from the access log       | [HTTP wide events](./guides/fastapi/http-wide-events.md#tune-via-domaintoml) |
| Make a handler consume faster or slower         | [Tuning Subscriptions](./guides/server/tuning-subscriptions.md) |
| Stop a Redis stream growing without bound       | [Tuning Subscriptions](./guides/server/tuning-subscriptions.md#stop-a-stream-from-growing-forever) |
| Pause a handler that keeps failing              | [Tuning Subscriptions](./guides/server/tuning-subscriptions.md#stop-a-failing-handler-from-burning-through-its-backlog) |
| Process events for the same entity in order     | [Tuning Subscriptions](./guides/server/tuning-subscriptions.md#process-events-for-the-same-entity-in-order) |
| See how far behind a subscription is            | [Tuning Subscriptions](./guides/server/tuning-subscriptions.md#check-how-far-behind-a-subscription-is) |
| Disable automatic logging configuration         | [Logging](./guides/server/logging.md#disable-auto-configuration) |
| Set up structured logging                       | [Logging](./guides/server/logging.md) |
| Add request-scoped context to logs              | [Logging](./guides/server/logging.md#use-structured-events-in-application-code) |
| Minimize logging noise in tests                 | [Logging](./guides/server/logging.md#minimize-noise-in-tests) |
| Monitor message flow in real time               | [Observability](./reference/server/observability.md) |
| Expose Prometheus metrics for the message pipeline | [Observability](./reference/server/observability.md) |
| Stream trace events via SSE                     | [Observability](./reference/server/observability.md) |
| Add distributed tracing with OpenTelemetry      | [OpenTelemetry Integration](./guides/server/opentelemetry.md) |
| Send spans and metrics to Jaeger, Datadog, or Grafana | [OpenTelemetry Integration](./guides/server/opentelemetry.md) |
| Instrument FastAPI endpoints with OTel          | [OpenTelemetry Integration](./guides/server/opentelemetry.md) |
| Run the async background server                 | [`protean server`](./reference/cli/runtime/server.md) |
| Use the CLI for development and operations      | [CLI](./reference/cli/index.md) |
| Understand the server engine architecture       | [Engine](./concepts/async-processing/engine.md) |
| Raise SQLAlchemy and Redis pool limits for production | [Harden the Server](./guides/server/hardening.md#raise-connection-pool-limits) |
| Expose Kubernetes liveness and readiness probes | [Harden the Server](./guides/server/hardening.md#expose-health-probes-to-kubernetes) |
| Add health endpoints to a FastAPI app           | [Harden the Server](./guides/server/hardening.md#fastapi-apps) |
| Trim old DLQ entries and alert on depth         | [Dead Letter Queues](./guides/server/dead-letter-queues.md#trim-old-entries-and-alert-on-depth) |
| Override DLQ retention per handler              | [Dead Letter Queues](./guides/server/dead-letter-queues.md#override-per-subscription) |
| Pick a subscription profile for a handler       | [Harden the Server](./guides/server/hardening.md#pick-a-subscription-profile) |
| Emit per-subscription OpenTelemetry metrics     | [Harden the Server](./guides/server/hardening.md#emit-opentelemetry-metrics) |
| Reload the server on file changes (dev)         | [Run the Server, Hot Reload](./guides/server/index.md#hot-reload-in-development) |
| Shut the server down gracefully                 | [Harden the Server](./guides/server/hardening.md#shut-down-gracefully) |
| Look up a specific hardening option or metric   | [Server Hardening Reference](./reference/server/hardening.md) |
| Learn about subscription types                  | [Subscription Types](./reference/server/subscription-types.md) |
| Configure subscriptions                         | [Server Configuration](./reference/server/configuration.md) |
| Run multiple workers with the supervisor        | [Supervisor](./reference/server/supervisor.md) |
| Use priority lanes for event processing         | [Priority Lanes](./concepts/async-processing/priority-lanes.md) |
| Use priority lanes for background workloads      | [Using Priority Lanes](./guides/server/using-priority-lanes.md) |
| Run a bulk migration with priority lanes        | [Running Data Migrations with Priority Lanes](./patterns/running-data-migrations-with-priority-lanes.md) |
| Move an application's events to another event store | [Moving Between Event Stores](./patterns/moving-between-event-stores.md) |
| Classify and handle errors in async handlers    | [Classify Async Processing Errors](./patterns/classify-async-processing-errors.md) |
| Handle message processing failures              | [Error Handling](./guides/server/error-handling.md) |
| Inspect and replay dead letter queue messages   | [Dead Letter Queues](./guides/server/dead-letter-queues.md) |
| Bulk-replay DLQ messages after a transient outage | [Dead Letter Queues: Bulk replay](./guides/server/dead-letter-queues.md#bulk-replay-after-a-transient-incident) |
| Purge unrecoverable DLQ messages                | [Dead Letter Queues: Purge](./guides/server/dead-letter-queues.md#purge-messages-that-will-never-succeed) |
| Automatically trim old DLQ entries              | [Dead Letter Queues: Trim old entries and alert on depth](./guides/server/dead-letter-queues.md#trim-old-entries-and-alert-on-depth) |
| Page on-call when a DLQ stream grows too deep   | [Dead Letter Queues: Route alerts to your paging system](./guides/server/dead-letter-queues.md#route-alerts-to-your-paging-system) |
| Configure retry and DLQ settings                | [Server Configuration](./reference/server/configuration.md#configuration-options-reference) |

## Check Compatibility

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Detect breaking changes in my domain model      | [Compatibility Checking](./guides/compatibility-checking.md) |
| Configure compatibility check strictness        | [Compatibility Checking](./guides/compatibility-checking.md#step-2-configure-strictness) |
| Set up pre-commit hooks for IR checks           | [Compatibility Checking](./guides/compatibility-checking.md#step-3-add-pre-commit-hooks) |
| Auto-fix stale IR during commit                 | [Compatibility Checking](./guides/compatibility-checking.md#protean-check-staleness) |
| Check multiple domains with one hook entry      | [Compatibility Checking](./guides/compatibility-checking.md#multi-domain-support) |
| Add IR compatibility checks to CI               | [Compatibility Checking](./guides/compatibility-checking.md#step-4-add-ci-checks) |
| Know whether a Protean upgrade will break me    | [Versioning Policy](./reference/versioning-policy.md) |
| Fail CI on Protean deprecation warnings         | [Versioning Policy](./reference/versioning-policy.md#enforce-it-in-ci) |
| Check whether an import is covered by the contract | [Stable Surface](./reference/stable-surface.md) |

## Enforce Architecture

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Enforce DDD architectural rules on every commit | [Architecture Fitness Functions](./guides/architecture-fitness-functions.md) |
| Look up a specific `protean check` rule         | [Fitness Function Catalog](./reference/fitness-functions.md) |
| Suppress a fitness finding on one element       | [Architecture Fitness Functions](./guides/architecture-fitness-functions.md#the-suppression-system) |
| Adopt a rule on a legacy domain gradually       | [Architecture Fitness Functions](./guides/architecture-fitness-functions.md#config-level-lintsuppressions) |
| Fail CI on architecture violations              | [Architecture Fitness Functions](./guides/architecture-fitness-functions.md#strictness-and-ci-gating) |
| Upload SARIF to GitHub Code Scanning            | [Architecture Fitness Functions](./guides/architecture-fitness-functions.md#sarif-github-code-scanning) |
| Write a custom fitness rule                      | [Architecture Fitness Functions](./guides/architecture-fitness-functions.md#writing-custom-rules) |

## Use the CLI

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Scaffold a new Protean project                  | [`protean new`](./reference/cli/project/new.md) |
| Validate a domain and see fitness diagnostics   | [`protean check`](./reference/cli/check.md) |
| Understand domain and element discovery         | [`protean` discovery](./reference/cli/project/discovery.md) |
| Open an interactive shell                       | [`protean shell`](./reference/cli/project/shell.md) |
| Run the async background server                 | [`protean server`](./reference/cli/runtime/server.md) |
| Run the observability dashboard                 | [`protean observatory`](./reference/cli/runtime/observatory.md) |
| Give a coding agent framework tools over MCP    | [`protean mcp`](./reference/cli/runtime/mcp.md) |
| Install agent instructions into a project       | [`protean dx`](./reference/cli/project/dx.md) |
| Manage database schemas                         | [`protean db`](./reference/cli/data/database.md) |
| Create and manage snapshots                     | [`protean snapshot`](./reference/cli/data/snapshot.md) |
| Rebuild projections from events                 | [`protean projection`](./reference/cli/data/projection.md) |
| Inspect events in the event store               | [`protean events`](./reference/cli/data/events.md) |
| Check event-store integrity                     | [`protean eventstore verify`](./reference/cli/data/eventstore.md) |
| Print the SQL for the event store's tables      | [`protean eventstore ddl`](./reference/cli/data/eventstore.md#protean-eventstore-ddl) |
| Delete event-store events that snapshots cover  | [`protean eventstore prune`](./reference/cli/data/eventstore.md#protean-eventstore-prune) |
| Generate JSON Schemas for domain elements       | [Schema Generation](./guides/compose-a-domain/schema-generation.md) |
| Render index DDL to `.sql` files                | [`protean schema render`](./reference/cli/schema.md#protean-schema-render) |
| View the event history of an aggregate          | [`protean events history`](./reference/cli/data/events.md) |
| Follow a causal chain by correlation ID         | [`protean events trace`](./reference/cli/data/events.md) |

## Evolve and Maintain

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Evolve an event safely from v1 to vN            | [Evolving Events Over Time](./guides/evolving-events.md) |
| Rename an event field without breaking readers  | [Evolving Events, Rename a field](./guides/evolving-events.md#rename-a-field-with-renamed_from) |
| Deprecate a field before removing it            | [Fields, Deprecating a field](./guides/domain-definition/fields.md#deprecating-a-field) |
| Deprecate and supersede an old event            | [Evolving Events, Deprecate](./guides/evolving-events.md#deprecate-and-supersede-an-old-event) |
| Transform old event schemas during replay       | [Event Upcasting](./guides/consume-state/event-upcasting.md) |
| Check schema compatibility before shipping      | [Compatibility Checking](./guides/compatibility-checking.md) |
| Add type checking to my domain code             | [Type Checking](./reference/type-checking/index.md) |

## Organize My Project

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Structure my project folders by domain concept  | [Organize by Domain Concept](./patterns/organize-by-domain-concept.md) |
| Scaffold a new project with the right structure | [`protean new`](./reference/cli/project/new.md) |

## Choose an Architecture

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Understand the three architectural pathways     | [Choose a Path](./guides/pathways/index.md) |
| Use DDD with application services               | [DDD Pathway](./guides/pathways/ddd.md) |
| Separate reads and writes with CQRS             | [CQRS Pathway](./guides/pathways/cqrs.md) |
| Use event sourcing for full audit trails        | [Event Sourcing Pathway](./guides/pathways/event-sourcing.md) |
| Decide whether to event-source an aggregate     | [Architecture Decision](./concepts/architecture/architecture-decision.md) |

## Test My Code

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Test domain model logic                         | [Domain Model Tests](./guides/testing/domain-model-tests.md) |
| Test application workflows (BDD-style)          | [Application Tests](./guides/testing/application-tests.md) |
| Test event-sourced aggregates with a fluent DSL | [Event Sourcing Tests](./guides/testing/event-sourcing-tests.md) |
| Test with real databases and brokers             | [Integration Tests](./guides/testing/integration-tests.md) |
| Process a command and wait for effects (sync + async) | [`process_and_wait`](./guides/testing/integration-tests.md#driving-flows-with-process_and_wait) |
| Catch query-cost regressions (count, over-fetch) | [Test Query Shape](./guides/testing/query-shape-tests.md) |
| Set up test fixtures and patterns               | [Fixtures and Patterns](./guides/testing/fixtures-and-patterns.md) |
| Set up databases for integration tests          | [Database Setup/Teardown](./patterns/setting-up-and-tearing-down-database-for-tests.md) |
| Test a full event-driven flow end-to-end        | [Test Event-Driven Flows](./patterns/testing-event-driven-flows.md) |
| Switch test environments (memory vs real adapters) | [Dual-Mode Testing](./patterns/dual-mode-testing.md) |
| Look up pytest plugin options and markers       | [Pytest Plugin Reference](./reference/testing/pytest-plugin.md) |

## Use Specific Technologies

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Use PostgreSQL                                  | [PostgreSQL Adapter](./reference/adapters/database/postgresql.md) |
| Use Elasticsearch                               | [Elasticsearch Adapter](./reference/adapters/database/elasticsearch.md) |
| Use Redis as a message broker                   | [Redis Broker](./reference/adapters/broker/redis.md) |
| Use the in-memory database                      | [Memory Adapter](./reference/adapters/database/memory.md) |
| Use SQLite                                      | [SQLite Adapter](./reference/adapters/database/sqlite.md) |
| Use Redis as a cache                            | [Redis Cache](./reference/adapters/cache/redis.md) |
| Use Message DB as an event store                | [Message DB](./reference/adapters/eventstore/message-db.md) |
| Write an event-store adapter                    | [Write an Event-Store Adapter](./guides/write-an-adapter/event-store.md) |
| Write a cache adapter                           | [Write a Cache Adapter](./guides/write-an-adapter/cache.md) |
| Write a broker adapter                          | [Write a Broker Adapter](./guides/write-an-adapter/broker.md) |
| Write a database adapter                        | [Write a Database Adapter](./guides/write-an-adapter/database.md) |
| Check what capabilities a database supports     | [Database Capabilities](./reference/adapters/database/index.md#database-capabilities) |
| Test a custom adapter for conformance           | [Conformance Testing](./reference/testing/conformance.md) |

## Look Up API Details

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Look up the exact signature of a base class     | [Python API Reference](./api/index.md) |
| Browse Domain class methods and options         | [Domain API](./api/domain.md) |
| See all field types and their parameters        | [Fields API](./api/fields/index.md) |

## Understand Internals

| I want to...                                    | Guide |
|-------------------------------------------------|-------|
| Generate the IR for my domain                  | [Inspecting the IR](./guides/compose-a-domain/inspecting-the-ir.md) |
| Understand the IR format and compatibility     | [IR Specification](./concepts/internals/ir-specification.md) |
| Understand how the field system works           | [Field System](./concepts/internals/field-system.md) |
| Learn why three field definition styles exist   | [Field System](./concepts/internals/field-system.md#why-three-definition-styles) |
| Understand how the query system works internally | [Query System](./concepts/internals/query-system.md) |
| Understand causation chain traversal internals  | [Event Sourcing Internals](./concepts/internals/event-sourcing.md#causation-chain-traversal) |
