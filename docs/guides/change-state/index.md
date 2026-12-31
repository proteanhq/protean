# Change State

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Protean provides two ways to change state: directly through Application Services, or through Commands and Command Handlers. A domain can use both. Each way loads an aggregate, invokes domain methods, and persists the result.

## Process Requests

The request processing pipeline receives requests to change state, whether from API endpoints, CLI commands, or background jobs.

### Application Services <span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Application services coordinate use cases by orchestrating aggregates and domain services. They receive requests from outside the domain and call the domain model to carry them out. The **DDD** pathway uses them for every request, and the other pathways can use them beside commands.

[Learn more about application services →](./application-services.md)

### Commands <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Commands are immutable data transfer objects expressing an intent to change state. They carry the data needed for a specific operation without containing any logic. Use these when following the **CQRS** or **Event Sourcing** pathway.

[Learn more about commands →](./commands.md)

### Command Handlers <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Command handlers receive commands, load the relevant aggregate, invoke domain methods, and persist the result. Each handler processes a specific command type.

[Learn more about command handlers →](./command-handlers.md)

## Persist Data

Once state has been changed through domain methods, it needs to be persisted. Protean provides a collection-oriented persistence abstraction.

### Repositories

Repositories are the persistence abstraction for aggregates. They provide a collection-like interface for adding, retrieving, and removing aggregates.

[Learn more about repositories →](./repositories.md)

### Persist Aggregates

Save aggregates through a repository's `add` method, with automatic transaction management via the Unit of Work pattern.

[Learn more about persisting aggregates →](./persist-aggregates.md)

### Retrieve Aggregates

Load and query aggregates using QuerySets, filters, Q objects, and lookup expressions.

[Learn more about retrieving aggregates →](./retrieve-aggregates.md)

### Temporal Queries <span class="pathway-tag pathway-tag-es">ES</span>

Reconstitute event-sourced aggregates at a specific version or point in time, enabling time-travel over the full event history.

[Learn more about temporal queries →](./temporal-queries.md)

### Unit of Work

The Unit of Work pattern provides automatic transaction management, ensuring that all changes within a single operation are committed or rolled back together.

[Learn more about the Unit of Work →](./unit-of-work.md)

### Custom Database Models <span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span>

Override the auto-generated storage schema with adapter-specific field types, custom table names, or multi-database deployments.

[Learn more about custom database models →](./database-models.md)

### Event Store Setup <span class="pathway-tag pathway-tag-es">ES</span>

Choose, configure, and operate an event store for event-sourced aggregates. Read events, inspect streams, and understand stream naming.

[Learn more about event store setup →](./event-store-setup.md)

### Snapshots <span class="pathway-tag pathway-tag-es">ES</span>

Optimize event-sourced aggregate loading with periodic state checkpoints. Configure thresholds and manage snapshots via CLI or API.

[Learn more about snapshots →](./snapshots.md)

### Move to Another Event Store <span class="pathway-tag pathway-tag-es">ES</span>

Copy an application's events and commands from one event store to another with a script, and point every subscription at the end of the new store.

[Learn more about moving to another event store →](./move-event-store.md)
