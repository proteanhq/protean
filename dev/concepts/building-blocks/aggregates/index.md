# Aggregates

## Why Aggregates?

In most systems, domain objects don't exist in isolation. An `Order` has `LineItems`, a `Customer` has `Addresses`, a `Project` has `Tasks`. Without clear boundaries, any piece of code can reach in and modify any related object, leading to inconsistent state, broken invariants, and tangled dependencies. When two concurrent requests modify the same cluster of objects, there's no natural place to detect the conflict.

Aggregates solve this by drawing an explicit boundary around a cluster of related objects. All changes within that boundary go through a single root entity (the **aggregate root**). The aggregate root enforces business rules, keeps the cluster consistent, and is the unit of persistence and concurrency control. Code outside the aggregate modifies internal objects only through methods on the root.

An aggregate is a cluster of domain objects that can be treated as a single unit for data changes. Each aggregate has a root entity, known as the aggregate root, responsible for enforcing business rules and ensuring the consistency of changes within the aggregate. In Protean, **aggregate** and **aggregate root** are treated as synonymous.

## Facts

### Aggregates are black boxes.

The external world communicates with aggregates solely through their published API. Aggregates, in turn, communicate with the external world through [domain events](https://docs.proteanhq.com/dev/concepts/building-blocks/events/index.md).

### Aggregates are versioned.

The version is a simple incrementing number. Every new aggregate instance starts with a version of `-1`. The version is incremented to `0` when the aggregate is first persisted, and increases by one on each subsequent save.

### Aggregates have concurrency control.

Aggregates are persisted with optimistic concurrency. If the expected version of the aggregate does not match the version in the database, the framework raises `ExpectedVersionError`. In a `@handle` method that is not nested in another Unit of Work, the framework retries this error automatically with exponential backoff. Each retry creates a fresh Unit of Work that re-reads the aggregate at the latest version. See [Version conflict auto-retry](https://docs.proteanhq.com/dev/guides/server/error-handling/#version-conflict-auto-retry) for configuration details and [Optimistic Concurrency as a Design Tool](https://docs.proteanhq.com/dev/patterns/optimistic-concurrency-as-design-tool/index.md) for handling different conflict categories.

### Aggregates enclose business invariants.

Aggregates contain invariants that should always be satisfied. Protean enforces an **always-valid guarantee**: invariants are checked automatically before and after every field change, not just at persistence time. This means an aggregate cluster can never exist in an invalid state once constraints and invariants have been defined. See [Invariants](https://docs.proteanhq.com/dev/concepts/foundations/invariants/#the-always-valid-guarantee) for the full explanation.

Invariants can be specified at the level of an aggregate's fields, the entire aggregate cluster, individual [entities](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md), or [domain services](https://docs.proteanhq.com/dev/concepts/building-blocks/domain-services/index.md) that operate on multiple aggregates.

### Aggregates declare their own indexes.

An aggregate knows how it will be queried, so it declares the indexes those query paths need with the `indexes=` option. Typical indexes are uniqueness on identifiers, composite ordering for hot paths, and partial indexes for active subsets. When the declaration stays on the aggregate instead of in a hand-maintained migration, each query shape and its index are defined together. See [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) and the [Index Aggregates for Query Paths](https://docs.proteanhq.com/dev/patterns/index-aggregates-for-query-paths/index.md) pattern.

## Object Graphs

Aggregates compose a graph of enclosed elements. The enclosed objects can nest other objects to any depth. Protean recommends at most 2 levels of nesting.

### Aggregates can hold two types of objects - Entities and Value Objects.

[Entities](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md) are objects with an identity. [Value objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md) don't have identity; their data defines their identity.

### Entities are accessible only via aggregates.

Entities within aggregates are loaded and accessible only through the aggregate. All changes to entities should be driven through the aggregates.

## Persistence

Protean always saves and loads data as whole aggregates. Each aggregate loads and manages the objects within its cluster.

### Aggregates persist data with the help of Repositories.

Aggregates are persisted and retrieved with the help of [repositories](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md). Repositories are collection-oriented - they mimic how a collection data type, like list, dictionary, and set, would work. Repositories can be augmented with custom methods to perform business queries.

### Aggregates are transaction boundaries.

All changes to aggregates are performed within a transaction. This means that all objects in the aggregates cluster are enclosed in a single transaction during persistence. This also means that all objects within an aggregate cluster are kept together in the same persistence store.

### Aggregates have configurable entity limits.

The object graph under an aggregate is loaded eagerly. A collection loads through a query on its child entity, so the child entity's `limit` class keyword caps it, at **100** entities by default. A collection with more rows than the cap loads only the first rows up to the cap, and raises no error. If you expect a collection to routinely exceed this limit, rethink your aggregate boundary. One approach is to split the aggregate into multiple aggregates, or to promote the underlying entity to an aggregate by itself. You can also set `limit=None` on the child entity to remove the cap entirely.

______________________________________________________________________

## Next steps

For practical details on defining and using aggregates in Protean, see the guide:

- [Aggregates](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md): Defining aggregates, fields, initialization, configuration options, and associations.

Not sure whether your concept should be an aggregate, entity, or value object?

- [Choosing Element Types](https://docs.proteanhq.com/dev/concepts/building-blocks/choosing-element-types/index.md): Decision guide with checklists and flowcharts.

For design guidance:

- [Design Small Aggregates](https://docs.proteanhq.com/dev/patterns/design-small-aggregates/index.md): Why smaller aggregates lead to better systems.
- [Encapsulate State Changes](https://docs.proteanhq.com/dev/patterns/encapsulate-state-changes/index.md): Protecting aggregate internals with controlled mutation.
- [Factory Methods for Aggregate Creation](https://docs.proteanhq.com/dev/patterns/factory-methods-for-aggregate-creation/index.md): Encapsulating complex construction logic.
- [Model Aggregate Lifecycle as a State Machine](https://docs.proteanhq.com/dev/patterns/aggregate-state-machines/index.md): Explicit states and guarded transitions.
- [Organize by Domain Concept](https://docs.proteanhq.com/dev/patterns/organize-by-domain-concept/index.md): Structuring code around domain concepts rather than technical layers.
- [One Aggregate Per Transaction](https://docs.proteanhq.com/dev/patterns/one-aggregate-per-transaction/index.md): Keeping transaction boundaries clean.
