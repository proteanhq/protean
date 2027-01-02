# How Do I...?

A task-oriented index into the Protean documentation. Find the guide you need by what you're trying to accomplish.

## Get Started

| I want to...                                                                     | Guide                                                                                   |
| -------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------- |
| Decide whether Protean is a good fit for my system                               | [Applicability Charter](https://docs.proteanhq.com/dev/overview/applicability/index.md) |
| Install Protean and its extras                                                   | [Installation](https://docs.proteanhq.com/dev/tutorials/installation/index.md)          |
| Compare Protean with FastAPI, Django, `eventsourcing`, KurrentDB, Axon or Marten | [Comparisons](https://docs.proteanhq.com/dev/overview/comparisons/index.md)             |
| See Protean working in under 20 lines                                            | [Hello, Protean!](https://docs.proteanhq.com/dev/tutorials/hello/index.md)              |
| Build a full domain in 5 minutes                                                 | [Quickstart](https://docs.proteanhq.com/dev/tutorials/quickstart/index.md)              |
| Follow a guided tutorial from scratch                                            | [Tutorial](https://docs.proteanhq.com/dev/tutorials/bookshelf/index.md)                 |
| Build an event-sourced application step by step                                  | [Fidelis tutorial](https://docs.proteanhq.com/dev/tutorials/fidelis/index.md)           |

## Model My Domain

| I want to...                                                                 | Guide                                                                                                                                                |
| ---------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------- |
| Define a root entity with business logic                                     | [Aggregates](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md)                                                            |
| Add a child object with identity to an aggregate                             | [Entities](https://docs.proteanhq.com/dev/guides/domain-definition/entities/index.md)                                                                |
| Create an immutable descriptive value (Money, Email, Address)                | [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md)                                                      |
| Create a copy of a value object with some fields changed                     | [Replace fields](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#replacing-fields)                                            |
| Carry an entity's data in a command or an event                              | [Carry entity data in a value object](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#projecting-entities-into-value-objects) |
| Convert a value object back into an entity instance                          | [Build an entity from a value object](https://docs.proteanhq.com/dev/guides/domain-definition/entities/#constructing-from-value-objects)             |
| Choose between an entity and a value object                                  | [Choosing Element Types](https://docs.proteanhq.com/dev/concepts/building-blocks/choosing-element-types/index.md)                                    |
| Model lookup or reference data (currencies, statuses, countries)             | [Model Reference Data as Domain Concepts](https://docs.proteanhq.com/dev/patterns/model-reference-data/index.md)                                     |
| Track created/updated timestamps and audit users (`created_by`/`updated_by`) | [Track Audit and Lifecycle Fields](https://docs.proteanhq.com/dev/patterns/track-audit-fields/index.md)                                              |
| Connect entities with relationships                                          | [Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md)                                                      |
| Add typed attributes to domain objects                                       | [Fields](https://docs.proteanhq.com/dev/guides/domain-definition/fields/index.md)                                                                    |
| Declare a field with an annotation and rules                                 | [Defining Fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/index.md)                                                          |
| Configure how aggregate IDs are generated                                    | [Identity](https://docs.proteanhq.com/dev/guides/domain-definition/identity/index.md)                                                                |
| Use integer or native UUID identifiers                                       | [Identity: Change the identity type](https://docs.proteanhq.com/dev/guides/domain-definition/identity/#change-the-identity-type)                     |
| Mint custom identifiers (epoch, prefixed, snowflake)                         | [Identity: Use a custom identity function](https://docs.proteanhq.com/dev/guides/domain-definition/identity/#use-a-custom-identity-function)         |
| Accept user-supplied identifiers (email, SKU, tax ID)                        | [Identity: Accept identities from the outside](https://docs.proteanhq.com/dev/guides/domain-definition/identity/#accept-identities-from-the-outside) |
| Define a domain event                                                        | [Events](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md)                                                                    |
| Understand field arguments and options                                       | [Arguments](https://docs.proteanhq.com/dev/reference/fields/arguments/index.md)                                                                      |
| Use simple scalar fields (`str`, `int`...)                                   | [Simple Fields](https://docs.proteanhq.com/dev/reference/fields/simple-fields/index.md)                                                              |
| Use container fields (`list`, `set`, `dict`)                                 | [Container Fields](https://docs.proteanhq.com/dev/reference/fields/container-fields/index.md)                                                        |
| Hold child entities in an aggregate                                          | [Association Fields](https://docs.proteanhq.com/dev/reference/fields/association-fields/index.md)                                                    |
| Declare an index on an aggregate or entity                                   | [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md)                                                        |
| Speed up a query that filters or sorts                                       | [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md)                                                        |
| Add a unique, composite, or partial index                                    | [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md)                                                        |

## Add Business Rules

| I want to...                                                         | Guide                                                                                                                   |
| -------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| Understand how Protean keeps domain objects always valid             | [The Always-Valid Domain](https://docs.proteanhq.com/dev/concepts/philosophy/always-valid/index.md)                     |
| Validate field values                                                | [Validations](https://docs.proteanhq.com/dev/guides/domain-behavior/validations/index.md)                               |
| Enforce business invariants                                          | [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md)                                 |
| Change aggregate state safely                                        | [Aggregate Mutation](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md)                 |
| Enforce allowed state transitions on a field                         | [Status Transitions](https://docs.proteanhq.com/dev/guides/domain-behavior/status-transitions/index.md)                 |
| Raise domain events from an aggregate                                | [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md)                         |
| Trace the full causal chain of commands and events                   | [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md) |
| Inject tenant, user, or request context into every event and command | [Message Enrichment](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/index.md)                 |
| Implement multi-tenancy in an event-driven system                    | [Isolate Tenants by Row](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/index.md)                  |
| Isolate data by tenant with row-level filtering                      | [Isolate Tenants by Row](https://docs.proteanhq.com/dev/guides/domain-behavior/multi-tenancy/index.md)                  |
| Coordinate logic across multiple aggregates                          | [Domain Services](https://docs.proteanhq.com/dev/guides/domain-behavior/domain-services/index.md)                       |
| Handle domain exceptions in endpoints and handlers                   | [Error Handling](https://docs.proteanhq.com/dev/guides/domain-behavior/error-handling/index.md)                         |
| Look up what raises an exception and what to do                      | [Exceptions](https://docs.proteanhq.com/dev/reference/exceptions/index.md)                                              |
| Model an aggregate's lifecycle as a state machine                    | [Aggregate State Machines](https://docs.proteanhq.com/dev/patterns/aggregate-state-machines/index.md)                   |

## Handle Requests and Change State

| I want to...                                                | Guide                                                                                                                                   | Pathway  |
| ----------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------- | -------- |
| Handle a user request synchronously                         | [Application Services](https://docs.proteanhq.com/dev/guides/change-state/application-services/index.md)                                | DDD      |
| Define a command representing user intent                   | [Commands](https://docs.proteanhq.com/dev/guides/change-state/commands/index.md)                                                        | CQRS, ES |
| Process a command and update an aggregate                   | [Command Handlers](https://docs.proteanhq.com/dev/guides/change-state/command-handlers/index.md)                                        | CQRS, ES |
| Choose between an application service and a command handler | [Application Service vs Command Handler](https://docs.proteanhq.com/dev/patterns/application-service-vs-command-handler/index.md)       | All      |
| Save an aggregate to the database                           | [Persist Aggregates](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md)                                    | All      |
| Load an aggregate by ID or query                            | [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md)                                  | All      |
| Load an aggregate at a specific version or time             | [Temporal Queries](https://docs.proteanhq.com/dev/guides/change-state/temporal-queries/index.md)                                        | ES       |
| Expose historical state for audit or compliance             | [Temporal Queries Pattern](https://docs.proteanhq.com/dev/patterns/temporal-queries/index.md)                                           | ES       |
| Define a custom repository with domain queries              | [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md)                                                | All      |
| Query aggregates with complex filters                       | [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md)                                  | All      |
| Paginate query results                                      | [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md)                                  | All      |
| Count matching records without loading them                 | [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/#counting-matches)                         | All      |
| Use Q objects for AND/OR/NOT queries                        | [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md)                                  | All      |
| Perform bulk updates or deletes                             | [Retrieve Aggregates](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/index.md)                                  | All      |
| Manage transactions                                         | [Unit of Work](https://docs.proteanhq.com/dev/guides/change-state/unit-of-work/index.md)                                                | All      |
| Override the database schema for an aggregate               | [Custom Database Models](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md)                                   | All      |
| Configure an event store for event sourcing                 | [Event Store Setup](https://docs.proteanhq.com/dev/guides/change-state/event-store-setup/index.md)                                      | ES       |
| Optimize aggregate loading with snapshots                   | [Snapshots](https://docs.proteanhq.com/dev/guides/change-state/snapshots/index.md)                                                      | ES       |
| Handle version conflicts (optimistic concurrency)           | [Optimistic Concurrency as a Design Tool](https://docs.proteanhq.com/dev/patterns/optimistic-concurrency-as-design-tool/index.md)       | All      |
| Prevent race conditions in concurrent event handlers        | [Designing for Concurrent Event Processing](https://docs.proteanhq.com/dev/patterns/designing-for-concurrent-event-processing/index.md) | All      |
| Configure or disable version conflict auto-retry            | [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry)                              | All      |

## React to State Changes

| I want to...                                                           | Guide                                                                                                                                                                                                           |
| ---------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Run side effects when an event fires                                   | [Event Handlers](https://docs.proteanhq.com/dev/guides/consume-state/event-handlers/index.md)                                                                                                                   |
| Call an external system from a handler without holding the transaction | [Calling External Systems from Handlers](https://docs.proteanhq.com/dev/patterns/calling-external-systems-from-handlers/index.md)                                                                               |
| Coordinate a multi-step process across aggregates                      | [Process Managers](https://docs.proteanhq.com/dev/guides/consume-state/process-managers/index.md)                                                                                                               |
| Correlate events to a running process                                  | [Process Managers](https://docs.proteanhq.com/dev/guides/consume-state/process-managers/index.md)                                                                                                               |
| Design a PM for production (idempotency, compensation, timeouts)       | [Coordinating Long-Running Processes](https://docs.proteanhq.com/dev/patterns/coordinating-long-running-processes/index.md)                                                                                     |
| Build a read-optimized view from events                                | [Projections](https://docs.proteanhq.com/dev/guides/consume-state/projections/index.md)                                                                                                                         |
| Decide how many projections to create and what each should contain     | [Projection Granularity](https://docs.proteanhq.com/dev/patterns/projection-granularity/index.md)                                                                                                               |
| Handle the delay between writing and reading in CQRS                   | [Eventual Consistency in UIs](https://docs.proteanhq.com/dev/patterns/eventual-consistency-in-uis/index.md)                                                                                                     |
| Define an event handler that maintains a projection                    | [Projectors](https://docs.proteanhq.com/dev/guides/consume-state/projectors/index.md)                                                                                                                           |
| Process a query and return results                                     | [Query Handlers](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/index.md)                                                                                                                   |
| Dispatch a named read intent                                           | [Query Handlers](https://docs.proteanhq.com/dev/guides/consume-state/query-handlers/index.md)                                                                                                                   |
| Treat projection rebuilds as a deployment operation                    | [Projection Rebuilds as Deployment](https://docs.proteanhq.com/dev/patterns/projection-rebuilds-as-deployment/index.md)                                                                                         |
| Rebuild a projection from historical events                            | [Rebuild a Projection](https://docs.proteanhq.com/dev/guides/consume-state/rebuild-projections/index.md), [`protean projection rebuild`](https://docs.proteanhq.com/dev/reference/cli/data/projection/index.md) |
| Check whether a projection is up to date (staleness, lag)              | [`protean projection status`](https://docs.proteanhq.com/dev/reference/cli/data/projection/#protean-projection-status)                                                                                          |
| Listen to messages from an external broker                             | [Subscribers](https://docs.proteanhq.com/dev/guides/consume-state/subscribers/index.md)                                                                                                                         |
| Use fact events for cross-context integration                          | [Fact Events as Integration Contracts](https://docs.proteanhq.com/dev/patterns/fact-events-as-integration-contracts/index.md)                                                                                   |
| Publish events to external brokers for other bounded contexts          | [External Event Dispatch](https://docs.proteanhq.com/dev/guides/server/external-event-dispatch/index.md)                                                                                                        |
| Follow the causal chain of a business operation                        | [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md)                                                                                         |
| Traverse causation chains programmatically                             | [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/#traversing-the-chain-programmatically)                                                           |
| Serialize events to CloudEvents v1.0 for external systems              | [CloudEvents Interoperability](https://docs.proteanhq.com/dev/guides/consume-state/cloudevents/index.md)                                                                                                        |
| Consume CloudEvents from external systems                              | [CloudEvents Interoperability](https://docs.proteanhq.com/dev/guides/consume-state/cloudevents/#consuming-cloudevents)                                                                                          |

## Set Up and Configure

| I want to...                                                           | Guide                                                                                                                |
| ---------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------- |
| Register domain elements                                               | [Register Elements](https://docs.proteanhq.com/dev/guides/compose-a-domain/register-elements/index.md)               |
| Initialize and activate a domain                                       | [Initialize Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/initialize-domain/index.md)               |
| Configure for production with environment overlays                     | [Configure for Production](https://docs.proteanhq.com/dev/guides/compose-a-domain/production-configuration/index.md) |
| Change database tables with migrations, from the dev box to production | [Run Schema Migrations](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-migrations/index.md)           |
| Choose a database, broker, cache, or event store adapter               | [Choosing Adapters](https://docs.proteanhq.com/dev/guides/compose-a-domain/choosing-adapters/index.md)               |
| Configure databases, brokers, and caches                               | [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md)                                     |
| Understand identity and ID generation                                  | [Identity](https://docs.proteanhq.com/dev/guides/domain-definition/identity/index.md)                                |
| Look up all identity configuration options                             | [Identity Reference](https://docs.proteanhq.com/dev/reference/domain-elements/identity/index.md)                     |
| Understand stream categories                                           | [Stream Categories](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md)             |
| Activate a domain for use                                              | [Activate Domain](https://docs.proteanhq.com/dev/guides/compose-a-domain/activate-domain/index.md)                   |
| Understand element bases and class keywords                            | [Element Bases](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/index.md)                     |
| Decide when to compose vs. initialize                                  | [When to Compose](https://docs.proteanhq.com/dev/guides/compose-a-domain/when-to-compose/index.md)                   |
| Understand the object model and element options                        | [Object Model](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/index.md)                       |

## Integrate with FastAPI

| I want to...                                   | Guide                                                                                           |
| ---------------------------------------------- | ----------------------------------------------------------------------------------------------- |
| Push domain context per HTTP request           | [FastAPI Integration](https://docs.proteanhq.com/dev/guides/fastapi/index.md)                   |
| Map URL prefixes to different domains          | [FastAPI Integration](https://docs.proteanhq.com/dev/guides/fastapi/#domain-context-middleware) |
| Map Protean exceptions to HTTP error responses | [FastAPI Integration](https://docs.proteanhq.com/dev/guides/fastapi/#exception-handlers)        |
| Use a custom resolver for domain routing       | [FastAPI Integration](https://docs.proteanhq.com/dev/guides/fastapi/#custom-resolver)           |

## Run in Production

| I want to...                                                          | Guide                                                                                                                                                           |
| --------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Process events and commands asynchronously                            | [Server](https://docs.proteanhq.com/dev/concepts/async-processing/index.md)                                                                                     |
| Know what ordering, delivery, and consistency each adapter guarantees | [Consistency & Delivery Guarantees](https://docs.proteanhq.com/dev/reference/guarantees/index.md)                                                               |
| Understand subscriptions and event processing                         | [Subscriptions](https://docs.proteanhq.com/dev/concepts/async-processing/subscriptions/index.md)                                                                |
| Use the outbox pattern for reliable messaging                         | [Using the Outbox](https://docs.proteanhq.com/dev/guides/server/outbox/index.md)                                                                                |
| Configure outbox retries, retention, and cleanup                      | [Using the Outbox](https://docs.proteanhq.com/dev/guides/server/outbox/#configure-retries)                                                                      |
| Reduce idle outbox polling with adaptive backoff                      | [Using the Outbox](https://docs.proteanhq.com/dev/guides/server/outbox/#reduce-idle-polling)                                                                    |
| Investigate abandoned outbox messages                                 | [Using the Outbox](https://docs.proteanhq.com/dev/guides/server/outbox/#investigate-abandoned-messages)                                                         |
| Understand the outbox pattern conceptually                            | [Outbox Pattern](https://docs.proteanhq.com/dev/concepts/async-processing/outbox/index.md)                                                                      |
| Dispatch published events to external brokers                         | [External Event Dispatch](https://docs.proteanhq.com/dev/guides/server/external-event-dispatch/index.md)                                                        |
| Understand how correlation IDs propagate end-to-end                   | [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/index.md)                                         |
| Inject correlation IDs into logs automatically                        | [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/#structured-logging-setup)                        |
| Pass a correlation ID from an API gateway                             | [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/#passing-correlation-ids-from-external-callers)   |
| Preserve correlation chains across services                           | [Correlation and Causation IDs](https://docs.proteanhq.com/dev/guides/observability/correlation-and-causation/#service-boundary-handling)                       |
| Configure logging                                                     | [Logging](https://docs.proteanhq.com/dev/guides/server/logging/#configure-via-domaintoml)                                                                       |
| Override the log level or format from the CLI                         | [Logging](https://docs.proteanhq.com/dev/guides/server/logging/#override-from-the-cli)                                                                          |
| Parse JSON logs                                                       | [Logging](https://docs.proteanhq.com/dev/guides/server/logging/#quick-start)                                                                                    |
| Enrich wide events with business context                              | [Logging](https://docs.proteanhq.com/dev/guides/server/logging/#enrich-wide-events-with-business-context)                                                       |
| Redact sensitive fields from logs                                     | [Logging Reference](https://docs.proteanhq.com/dev/reference/logging/#redaction)                                                                                |
| Tail the access log                                                   | [Logging Reference](https://docs.proteanhq.com/dev/reference/logging/#proteanaccess)                                                                            |
| Sample wide events at scale                                           | [Logging](https://docs.proteanhq.com/dev/guides/server/logging/#control-wide-event-volume-with-tail-sampling)                                                   |
| Emit a security event for SIEM                                        | [Logging](https://docs.proteanhq.com/dev/guides/server/logging/#emit-a-security-event)                                                                          |
| Log one wide event per HTTP request                                   | [HTTP wide events](https://docs.proteanhq.com/dev/guides/fastapi/http-wide-events/index.md)                                                                     |
| Correlate HTTP and domain wide events                                 | [HTTP wide events](https://docs.proteanhq.com/dev/guides/fastapi/http-wide-events/#correlate-http-and-domain-events)                                            |
| Exclude health checks from the access log                             | [HTTP wide events](https://docs.proteanhq.com/dev/guides/fastapi/http-wide-events/#tune-via-domaintoml)                                                         |
| Make a handler consume faster or slower                               | [Tuning Subscriptions](https://docs.proteanhq.com/dev/guides/server/tuning-subscriptions/index.md)                                                              |
| Stop a Redis stream growing without bound                             | [Tuning Subscriptions](https://docs.proteanhq.com/dev/guides/server/tuning-subscriptions/#stop-a-stream-from-growing-forever)                                   |
| Pause a handler that keeps failing                                    | [Tuning Subscriptions](https://docs.proteanhq.com/dev/guides/server/tuning-subscriptions/#stop-a-failing-handler-from-burning-through-its-backlog)              |
| Process events for the same entity in order                           | [Tuning Subscriptions](https://docs.proteanhq.com/dev/guides/server/tuning-subscriptions/#process-events-for-the-same-entity-in-order)                          |
| See how far behind a subscription is                                  | [Tuning Subscriptions](https://docs.proteanhq.com/dev/guides/server/tuning-subscriptions/#check-how-far-behind-a-subscription-is)                               |
| Disable automatic logging configuration                               | [Logging](https://docs.proteanhq.com/dev/guides/server/logging/#disable-auto-configuration)                                                                     |
| Set up structured logging                                             | [Logging](https://docs.proteanhq.com/dev/guides/server/logging/index.md)                                                                                        |
| Add request-scoped context to logs                                    | [Logging](https://docs.proteanhq.com/dev/guides/server/logging/#use-structured-events-in-application-code)                                                      |
| Minimize logging noise in tests                                       | [Logging](https://docs.proteanhq.com/dev/guides/server/logging/#minimize-noise-in-tests)                                                                        |
| Monitor message flow in real time                                     | [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md)                                                                         |
| Expose Prometheus metrics for the message pipeline                    | [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md)                                                                         |
| Stream trace events via SSE                                           | [Observability](https://docs.proteanhq.com/dev/reference/server/observability/index.md)                                                                         |
| Add distributed tracing with OpenTelemetry                            | [OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md)                                                                |
| Send spans and metrics to Jaeger, Datadog, or Grafana                 | [OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md)                                                                |
| Instrument FastAPI endpoints with OTel                                | [OpenTelemetry Integration](https://docs.proteanhq.com/dev/guides/server/opentelemetry/index.md)                                                                |
| Run the async background server                                       | [`protean server`](https://docs.proteanhq.com/dev/reference/cli/runtime/server/index.md)                                                                        |
| Use the CLI for development and operations                            | [CLI](https://docs.proteanhq.com/dev/reference/cli/index.md)                                                                                                    |
| Understand the server engine architecture                             | [Engine](https://docs.proteanhq.com/dev/concepts/async-processing/engine/index.md)                                                                              |
| Raise SQLAlchemy and Redis pool limits for production                 | [Harden the Server](https://docs.proteanhq.com/dev/guides/server/hardening/#raise-connection-pool-limits)                                                       |
| Expose Kubernetes liveness and readiness probes                       | [Harden the Server](https://docs.proteanhq.com/dev/guides/server/hardening/#expose-health-probes-to-kubernetes)                                                 |
| Add health endpoints to a FastAPI app                                 | [Harden the Server](https://docs.proteanhq.com/dev/guides/server/hardening/#fastapi-apps)                                                                       |
| Trim old DLQ entries and alert on depth                               | [Dead Letter Queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/#trim-old-entries-and-alert-on-depth)                                      |
| Override DLQ retention per handler                                    | [Dead Letter Queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/#override-per-subscription)                                                |
| Pick a subscription profile for a handler                             | [Harden the Server](https://docs.proteanhq.com/dev/guides/server/hardening/#pick-a-subscription-profile)                                                        |
| Emit per-subscription OpenTelemetry metrics                           | [Harden the Server](https://docs.proteanhq.com/dev/guides/server/hardening/#emit-opentelemetry-metrics)                                                         |
| Reload the server on file changes (dev)                               | [Run the Server, Hot Reload](https://docs.proteanhq.com/dev/guides/server/#hot-reload-in-development)                                                           |
| Shut the server down gracefully                                       | [Harden the Server](https://docs.proteanhq.com/dev/guides/server/hardening/#shut-down-gracefully)                                                               |
| Look up a specific hardening option or metric                         | [Server Hardening Reference](https://docs.proteanhq.com/dev/reference/server/hardening/index.md)                                                                |
| Learn about subscription types                                        | [Subscription Types](https://docs.proteanhq.com/dev/reference/server/subscription-types/index.md)                                                               |
| Configure subscriptions                                               | [Server Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/index.md)                                                                  |
| Run multiple workers with the supervisor                              | [Supervisor](https://docs.proteanhq.com/dev/reference/server/supervisor/index.md)                                                                               |
| Use priority lanes for event processing                               | [Priority Lanes](https://docs.proteanhq.com/dev/concepts/async-processing/priority-lanes/index.md)                                                              |
| Use priority lanes for background workloads                           | [Using Priority Lanes](https://docs.proteanhq.com/dev/guides/server/using-priority-lanes/index.md)                                                              |
| Run a bulk migration with priority lanes                              | [Running Data Migrations with Priority Lanes](https://docs.proteanhq.com/dev/patterns/running-data-migrations-with-priority-lanes/index.md)                     |
| Move an application's events to another event store                   | [Move to Another Event Store](https://docs.proteanhq.com/dev/guides/change-state/move-event-store/index.md)                                                     |
| Classify and handle errors in async handlers                          | [Classify Async Processing Errors](https://docs.proteanhq.com/dev/patterns/classify-async-processing-errors/index.md)                                           |
| Handle message processing failures                                    | [Error Handling](https://docs.proteanhq.com/dev/guides/server/error-handling/index.md)                                                                          |
| Inspect and replay dead letter queue messages                         | [Dead Letter Queues](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/index.md)                                                                  |
| Bulk-replay DLQ messages after a transient outage                     | [Dead Letter Queues: Bulk replay](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/#bulk-replay-after-a-transient-incident)                      |
| Purge unrecoverable DLQ messages                                      | [Dead Letter Queues: Purge](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/#purge-messages-that-will-never-succeed)                            |
| Automatically trim old DLQ entries                                    | [Dead Letter Queues: Trim old entries and alert on depth](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/#trim-old-entries-and-alert-on-depth) |
| Page on-call when a DLQ stream grows too deep                         | [Dead Letter Queues: Route alerts to your paging system](https://docs.proteanhq.com/dev/guides/server/dead-letter-queues/#route-alerts-to-your-paging-system)   |
| Configure retry and DLQ settings                                      | [Server Configuration](https://docs.proteanhq.com/dev/reference/server/configuration/#configuration-options-reference)                                          |

## Check Compatibility

| I want to...                                       | Guide                                                                                                                        |
| -------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| Detect breaking changes in my domain model         | [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md)                              |
| Configure compatibility check strictness           | [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/#step-2-configure-strictness)          |
| Set up pre-commit hooks for IR checks              | [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/#step-3-add-pre-commit-hooks)          |
| Auto-fix stale IR during commit                    | [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/#protean-check-staleness)              |
| Check multiple domains with one hook entry         | [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/#multi-domain-support)                 |
| Add IR compatibility checks to CI                  | [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/#step-4-add-ci-checks)                 |
| Remove a deprecated element or field               | [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/#remove-a-deprecated-element-or-field) |
| Know whether a Protean upgrade will break me       | [Versioning Policy](https://docs.proteanhq.com/dev/reference/versioning-policy/index.md)                                     |
| Fail CI on Protean deprecation warnings            | [Versioning Policy](https://docs.proteanhq.com/dev/reference/versioning-policy/#enforce-it-in-ci)                            |
| Check whether an import is covered by the contract | [Stable Surface](https://docs.proteanhq.com/dev/reference/stable-surface/index.md)                                           |

## Enforce Architecture

| I want to...                                    | Guide                                                                                                                                 |
| ----------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------- |
| Enforce DDD architectural rules on every commit | [Architecture Fitness Functions](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/index.md)                       |
| Look up a specific `protean check` rule         | [Fitness Function Catalog](https://docs.proteanhq.com/dev/reference/fitness-functions/index.md)                                       |
| Suppress a fitness finding on one element       | [Architecture Fitness Functions](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/#the-suppression-system)        |
| Adopt a rule on a legacy domain gradually       | [Architecture Fitness Functions](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/#config-level-lintsuppressions) |
| Fail CI on architecture violations              | [Architecture Fitness Functions](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/#strictness-and-ci-gating)      |
| Upload SARIF to GitHub Code Scanning            | [Architecture Fitness Functions](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/#sarif-github-code-scanning)    |
| Write a custom fitness rule                     | [Architecture Fitness Functions](https://docs.proteanhq.com/dev/guides/architecture-fitness-functions/#writing-custom-rules)          |

## Use the CLI

| I want to...                                   | Guide                                                                                                                                                                                                   |
| ---------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Scaffold a new Protean project                 | [`protean new`](https://docs.proteanhq.com/dev/reference/cli/project/new/index.md)                                                                                                                      |
| Validate a domain and see fitness diagnostics  | [`protean check`](https://docs.proteanhq.com/dev/reference/cli/check/index.md)                                                                                                                          |
| Understand domain and element discovery        | [`protean` discovery](https://docs.proteanhq.com/dev/reference/cli/project/discovery/index.md)                                                                                                          |
| Open an interactive shell                      | [`protean shell`](https://docs.proteanhq.com/dev/reference/cli/project/shell/index.md)                                                                                                                  |
| Run the async background server                | [`protean server`](https://docs.proteanhq.com/dev/reference/cli/runtime/server/index.md)                                                                                                                |
| Run the observability dashboard                | [`protean observatory`](https://docs.proteanhq.com/dev/reference/cli/runtime/observatory/index.md)                                                                                                      |
| Give a coding agent framework tools over MCP   | [`protean mcp`](https://docs.proteanhq.com/dev/reference/cli/runtime/mcp/index.md)                                                                                                                      |
| Install agent instructions into a project      | [`protean dx`](https://docs.proteanhq.com/dev/reference/cli/project/dx/index.md)                                                                                                                        |
| Manage database schemas                        | [`protean db`](https://docs.proteanhq.com/dev/reference/cli/data/database/index.md)                                                                                                                     |
| Create and manage snapshots                    | [`protean snapshot`](https://docs.proteanhq.com/dev/reference/cli/data/snapshot/index.md)                                                                                                               |
| Rebuild projections from events                | [Rebuild a Projection](https://docs.proteanhq.com/dev/guides/consume-state/rebuild-projections/index.md), [`protean projection`](https://docs.proteanhq.com/dev/reference/cli/data/projection/index.md) |
| Inspect events in the event store              | [`protean events`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md)                                                                                                                   |
| Check event-store integrity                    | [`protean eventstore verify`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/index.md)                                                                                                    |
| Print the SQL for the event store's tables     | [`protean eventstore ddl`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#protean-eventstore-ddl)                                                                                        |
| Delete event-store events that snapshots cover | [`protean eventstore prune`](https://docs.proteanhq.com/dev/reference/cli/data/eventstore/#protean-eventstore-prune)                                                                                    |
| Generate JSON Schemas for domain elements      | [Schema Generation](https://docs.proteanhq.com/dev/guides/compose-a-domain/schema-generation/index.md)                                                                                                  |
| Render index DDL to `.sql` files               | [`protean schema render`](https://docs.proteanhq.com/dev/reference/cli/schema/#protean-schema-render)                                                                                                   |
| View the event history of an aggregate         | [`protean events history`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md)                                                                                                           |
| Follow a causal chain by correlation ID        | [`protean events trace`](https://docs.proteanhq.com/dev/reference/cli/data/events/index.md)                                                                                                             |

## Evolve and Maintain

| I want to...                                   | Guide                                                                                                                      |
| ---------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Evolve an event safely from v1 to vN           | [Evolving Events Over Time](https://docs.proteanhq.com/dev/guides/evolving-events/index.md)                                |
| Rename an event field without breaking readers | [Evolving Events, Rename a field](https://docs.proteanhq.com/dev/guides/evolving-events/#rename-a-field-with-renamed_from) |
| Deprecate a field before removing it           | [Fields, Deprecating a field](https://docs.proteanhq.com/dev/guides/domain-definition/fields/#deprecating-a-field)         |
| Deprecate and supersede an old event           | [Evolving Events, Deprecate](https://docs.proteanhq.com/dev/guides/evolving-events/#deprecate-and-supersede-an-old-event)  |
| Transform old event schemas during replay      | [Event Upcasting](https://docs.proteanhq.com/dev/guides/consume-state/event-upcasting/index.md)                            |
| Check schema compatibility before shipping     | [Compatibility Checking](https://docs.proteanhq.com/dev/guides/compatibility-checking/index.md)                            |
| Add type checking to my domain code            | [Type Checking](https://docs.proteanhq.com/dev/reference/type-checking/index.md)                                           |

## Organize My Project

| I want to...                                    | Guide                                                                                                     |
| ----------------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| Structure my project folders by domain concept  | [Organize by Domain Concept](https://docs.proteanhq.com/dev/patterns/organize-by-domain-concept/index.md) |
| Scaffold a new project with the right structure | [`protean new`](https://docs.proteanhq.com/dev/reference/cli/project/new/index.md)                        |

## Choose an Architecture

| I want to...                                | Guide                                                                                                        |
| ------------------------------------------- | ------------------------------------------------------------------------------------------------------------ |
| Understand the three architectural pathways | [Choose a Path](https://docs.proteanhq.com/dev/guides/pathways/index.md)                                     |
| Use DDD with application services           | [DDD Pathway](https://docs.proteanhq.com/dev/guides/pathways/ddd/index.md)                                   |
| Separate reads and writes with CQRS         | [CQRS Pathway](https://docs.proteanhq.com/dev/guides/pathways/cqrs/index.md)                                 |
| Use event sourcing for full audit trails    | [Event Sourcing Pathway](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md)             |
| Decide whether to event-source an aggregate | [Architecture Decision](https://docs.proteanhq.com/dev/concepts/architecture/architecture-decision/index.md) |

## Test My Code

| I want to...                                          | Guide                                                                                                                      |
| ----------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Test domain model logic                               | [Domain Model Tests](https://docs.proteanhq.com/dev/guides/testing/domain-model-tests/index.md)                            |
| Test application workflows (BDD-style)                | [Application Tests](https://docs.proteanhq.com/dev/guides/testing/application-tests/index.md)                              |
| Test event-sourced aggregates with a fluent DSL       | [Event Sourcing Tests](https://docs.proteanhq.com/dev/guides/testing/event-sourcing-tests/index.md)                        |
| Test with real databases and brokers                  | [Integration Tests](https://docs.proteanhq.com/dev/guides/testing/integration-tests/index.md)                              |
| Process a command and wait for effects (sync + async) | [`process_and_wait`](https://docs.proteanhq.com/dev/guides/testing/integration-tests/#driving-flows-with-process_and_wait) |
| Catch query-cost regressions (count, over-fetch)      | [Test Query Shape](https://docs.proteanhq.com/dev/guides/testing/query-shape-tests/index.md)                               |
| Set up test fixtures and patterns                     | [Fixtures and Patterns](https://docs.proteanhq.com/dev/guides/testing/fixtures-and-patterns/index.md)                      |
| Set up databases for integration tests                | [Database Setup/Teardown](https://docs.proteanhq.com/dev/patterns/setting-up-and-tearing-down-database-for-tests/index.md) |
| Test a full event-driven flow end-to-end              | [Test Event-Driven Flows](https://docs.proteanhq.com/dev/patterns/testing-event-driven-flows/index.md)                     |
| Switch test environments (memory vs real adapters)    | [Dual-Mode Testing](https://docs.proteanhq.com/dev/patterns/dual-mode-testing/index.md)                                    |
| Look up pytest plugin options and markers             | [Pytest Plugin Reference](https://docs.proteanhq.com/dev/reference/testing/pytest-plugin/index.md)                         |

## Use Specific Technologies

| I want to...                                | Guide                                                                                                       |
| ------------------------------------------- | ----------------------------------------------------------------------------------------------------------- |
| Use PostgreSQL                              | [PostgreSQL Adapter](https://docs.proteanhq.com/dev/reference/adapters/database/postgresql/index.md)        |
| Use Elasticsearch                           | [Elasticsearch Adapter](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/index.md)  |
| Use Redis as a message broker               | [Redis Broker](https://docs.proteanhq.com/dev/reference/adapters/broker/redis/index.md)                     |
| Use the in-memory database                  | [Memory Adapter](https://docs.proteanhq.com/dev/reference/adapters/database/memory/index.md)                |
| Use SQLite                                  | [SQLite Adapter](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/index.md)                |
| Use Redis as a cache                        | [Redis Cache](https://docs.proteanhq.com/dev/reference/adapters/cache/redis/index.md)                       |
| Use Message DB as an event store            | [Message DB](https://docs.proteanhq.com/dev/reference/adapters/eventstore/message-db/index.md)              |
| Write an event-store adapter                | [Write an Event-Store Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/event-store/index.md) |
| Write a cache adapter                       | [Write a Cache Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/cache/index.md)              |
| Write a broker adapter                      | [Write a Broker Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/broker/index.md)            |
| Write a database adapter                    | [Write a Database Adapter](https://docs.proteanhq.com/dev/guides/write-an-adapter/database/index.md)        |
| Check what capabilities a database supports | [Database Capabilities](https://docs.proteanhq.com/dev/reference/adapters/database/#database-capabilities)  |
| Test a custom adapter for conformance       | [Conformance Testing](https://docs.proteanhq.com/dev/reference/testing/conformance/index.md)                |

## Look Up API Details

| I want to...                                | Guide                                                                         |
| ------------------------------------------- | ----------------------------------------------------------------------------- |
| Look up the exact signature of a base class | [Python API Reference](https://docs.proteanhq.com/dev/reference/api/index.md) |
| Browse Domain class methods and options     | [Domain API](https://docs.proteanhq.com/dev/reference/api/domain/index.md)    |
| See all field types and their parameters    | [Fields API](https://docs.proteanhq.com/dev/reference/api/fields/index.md)    |

## Understand Internals

| I want to...                                     | Guide                                                                                                                   |
| ------------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------- |
| Generate the IR for my domain                    | [Inspecting the IR](https://docs.proteanhq.com/dev/guides/compose-a-domain/inspecting-the-ir/index.md)                  |
| Understand the IR format and compatibility       | [IR Specification](https://docs.proteanhq.com/dev/reference/ir-specification/index.md)                                  |
| Understand how the field system works            | [Field System](https://docs.proteanhq.com/dev/concepts/internals/field-system/index.md)                                 |
| Learn how a declaration becomes a field          | [Field System](https://docs.proteanhq.com/dev/concepts/internals/field-system/#why-three-definition-styles)             |
| Understand how the query system works internally | [QuerySet internals](https://docs.proteanhq.com/dev/concepts/internals/query-system/index.md)                           |
| Understand causation chain traversal internals   | [Event Sourcing Internals](https://docs.proteanhq.com/dev/concepts/internals/event-sourcing/#causation-chain-traversal) |
