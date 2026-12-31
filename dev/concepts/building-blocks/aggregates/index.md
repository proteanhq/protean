# Aggregates

## Why Aggregates?

In most systems, domain objects don't exist in isolation. An `Order` has `LineItems`, a `Customer` has `Addresses`, a `Project` has `Tasks`. Without clear boundaries, any piece of code can reach in and modify any related object, leading to inconsistent state, broken invariants, and tangled dependencies. When two concurrent requests modify the same cluster of objects, there's no natural place to detect the conflict.

Aggregates solve this by drawing an explicit boundary around a cluster of related objects. All changes within that boundary go through a single root entity (the **aggregate root**). The aggregate root enforces business rules, keeps the cluster consistent, and is the unit of persistence and concurrency control. Code outside the aggregate modifies internal objects only through methods on the root.

An aggregate represents a domain concept that has a unique identity and changes over time. It is a cluster of domain objects that can be treated as a single unit for data changes. Each aggregate has a root entity, known as the aggregate root, responsible for enforcing business rules and ensuring the consistency of changes within the aggregate. In Protean, **aggregate** and **aggregate root** are treated as synonymous.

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

### Aggregates change state through their own methods.

Each business operation is a method on the aggregate, such as `account.withdraw()`. The method holds the business logic, changes the state and raises the events that record the change. Code outside the aggregate calls the method and sets no field itself.

When the fields are set from outside, the aggregate becomes a passive data container. This is the **anemic domain model** anti-pattern. The business logic is then spread over the callers, and each of them has to raise the right event. [Encapsulate State Changes](https://docs.proteanhq.com/dev/patterns/encapsulate-state-changes/index.md) shows the problem and the fix in code.

An element of the application layer, such as a [command handler](https://docs.proteanhq.com/dev/concepts/building-blocks/command-handlers/index.md), an [application service](https://docs.proteanhq.com/dev/concepts/building-blocks/application-services/index.md) or an [event handler](https://docs.proteanhq.com/dev/concepts/building-blocks/event-handlers/index.md), loads the aggregate, calls the method and saves the aggregate:

An event-sourced aggregate changes its fields only in its `@apply` methods. The repository stores only the events, so a load would lose a change that no event records. [The Single Source of Truth](https://docs.proteanhq.com/dev/concepts/internals/event-sourcing/#the-single-source-of-truth) explains why a live command and a replay run the same methods. [Mutating Aggregates](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md) shows the code.

### Aggregates move through a lifecycle.

Many aggregates are state machines. An order goes from draft to placed, confirmed, shipped and delivered. The rules on which state can follow which are business rules, so the aggregate holds them as a map on its status field. Protean then refuses a move that the map does not list.

Setting a state that is already set is a case of its own, and you decide it for each state:

- **An error.** Approving a review twice points to a mistake in the caller. Protean refuses the second assignment by default.
- **A repeat that changes nothing.** Two requests can cancel the same order at the same time, and both can succeed. The map lists the state among its own targets.
- **A final state.** The map has no entry for the state, so every move out of it is refused. An assignment of the same state is refused too.

When an `atomic_change` block ends, Protean checks the move from the state at the start of the block to the state at its end. A status that is the same at both ends passes, even in a final state. An `@apply` method that `raise_()` calls runs in its own block, so Protean checks the move of each event, also inside an outer block.

[Status Transitions](https://docs.proteanhq.com/dev/guides/domain-behavior/status-transitions/index.md) shows the code. [Model Aggregate Lifecycle as a State Machine](https://docs.proteanhq.com/dev/patterns/aggregate-state-machines/index.md) covers the design of the states.

### Aggregates declare their own indexes.

An aggregate knows how it will be queried, so it declares the indexes those query paths need with the `indexes=` option. Typical indexes are uniqueness on identifiers, composite ordering for hot paths, and partial indexes for active subsets. When the declaration stays on the aggregate instead of in a hand-maintained migration, each query shape and its index are defined together. See [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) and the [Index Aggregates for Query Paths](https://docs.proteanhq.com/dev/patterns/index-aggregates-for-query-paths/index.md) pattern.

## Object Graphs

Aggregates compose a graph of enclosed elements. The enclosed objects can nest other objects to any depth. Protean recommends at most 2 levels of nesting.

### Aggregates can hold two types of objects - Entities and Value Objects.

[Entities](https://docs.proteanhq.com/dev/concepts/building-blocks/entities/index.md) are objects with an identity. [Value objects](https://docs.proteanhq.com/dev/concepts/building-blocks/value-objects/index.md) don't have identity; their data defines their identity.

A field that holds entities is either a **child list** or a **single-child field**. A child list is annotated with a list of one entity class, such as `list[Comment]`. A single-child field is annotated with one entity class, such as `Note | None`.

### Entities are accessible only via aggregates.

Entities within aggregates are loaded and accessible only through the aggregate. All changes to entities should be driven through the aggregates.

### Aggregates refer to each other by identity.

An aggregate never holds a direct object reference to another aggregate. It stores the other aggregate's identity in a simple field. A direct reference would couple the transactions of two clusters that keep their own consistency. A reference by identity lets you load, persist and deploy each aggregate on its own. [Refer to another aggregate](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/#cross-aggregate-references) shows the code.

### Aggregates load their entities with them.

The object graph under an aggregate is loaded eagerly. A repository loads the enclosed entities, at every depth, together with the aggregate. This holds for `get`, `get_or_none`, `find_by`, `find()` and `query`. A listing therefore runs more queries for the entities of each aggregate it returns.

An aggregate is a consistency boundary, and its invariants can span the root and its children. A check on part of the graph could miss a broken rule.

The parent field of each loaded entity holds the loaded parent object. After `post = repository.get(post_id)`, `post.comments[0].post is post` is true, and the link shows the post's unsaved changes. A child invariant that reads its parent sees that object during the load. The invariant can read the parent's fields and its collections, such as `self.post.comments`. A child you load through its own repository has no loaded parent, so its link fetches the parent on first read.

### Aggregates save their entities with them.

When an aggregate is persisted, all enclosed entities are persisted together as part of the same transaction. They cannot exist independently.

A repository has no method that deletes an aggregate. `_dao.delete()` deletes only the row of the aggregate, and leaves the rows of its entities. To delete those rows too, first remove the entities from the aggregate and save it. Then call `_dao.delete()`.

These steps delete every row only when the aggregate can lose all its entities and has loaded all of them. A rule on the child field, such as required, `min_length` or `frozen`, or an invariant that needs a child, rejects the removal. A child list with more rows than its [`limit`](#aggregates-have-configurable-entity-limits), at any depth, leaves the rows it did not load. In both cases, delete the entity rows directly in the database, and then delete the row of the aggregate.

#### Removed entities

Removing a stored entity from a child list marks it for deletion during the next persistence operation, unless [another parent has already saved it](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/#entities-saved-under-another-parent). This holds for the list calls that remove an entity, and for an assigned list that leaves the entity out. Removing an entity that was never stored drops it from the pending changes, so the save writes nothing for it.

The save deletes only rows that the aggregate loaded. A child list loads at most as many rows as the [`limit`](#aggregates-have-configurable-entity-limits) of its child entity. When the database holds more, `clear()` and a save leave the rest, and the next load returns them.

The save also deletes the loaded entities enclosed in a removed entity, at every depth. This holds for an entity removed from a child list, and for a single child set to `None` or replaced. The save deletes each row after the rows enclosed in it.

The save keeps an enclosed entity that [another parent has already saved](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/#entities-saved-under-another-parent). It also keeps a stored enclosed entity that you assign to the single-child field that held the removed entity. The entities enclosed in a kept entity stay with it.

#### Entities added back

An entity removed from one field of its parent and added to another field keeps its row and the entities enclosed in it.

A stored entity removed from a child list and added back to the same field before the save also keeps its row and the entities enclosed in it. This holds for the removed object. It also holds for a copy that you load through the entity's own repository, when the same entities are stored under both. An entity from a second load of the aggregate [raises](https://docs.proteanhq.com/dev/reference/fields/association-fields/#entities-of-another-aggregate). A copy loaded before an enclosed entity was stored or deleted replaces the stored entity, and the save stores what the copy holds.

A new object with the same identity replaces the stored entity. The save then deletes the entities enclosed in the stored entity, and stores the new object with the entities you gave it. Remove the new object before you add the stored entity back.

When a save has already deleted the entity, adding the removed object back stores it again, together with the entities it holds.

#### Replaced single children

A new object assigned to a single-child field replaces the stored entity when it carries the same identity, also when you set the field to `None` first. The save deletes the stored entity and the entities enclosed in it, and then stores the new object with the entities you gave it.

Two fields declared with `HasOne(...)` can hold the same stored entity, such as the `head` and `deputy` of a `Department`. While `deputy` holds the stored entity, a new object with the same identity in `head` makes the save raise `ValidationError` and write nothing. Do one of these before you save:

- Assign the new object to `deputy` too.
- Set `deputy` to `None`.

When more `HasOne(...)` fields of the `Department` hold the stored entity, make one of these changes in each of them.

To keep an entity enclosed in the stored entity, such as a `Mark` in the `marks` list of a `Note`:

1. Build the new `Note` with an empty list, as in `Note(id=note.id, text="New", marks=[])`.
1. Assign the new `Note` to the single-child field of the aggregate.
1. Append the stored `Mark` to the `marks` list of the new `Note`. When a single-child field of the `Note` holds the enclosed entity, assign the entity to that field.

Passing the stored `Mark` to the constructor of the new `Note` raises `IncorrectUsageError`, because the new `Note` has not joined the aggregate.

A child entity field that you pass when you build the new object shows only what you passed. Until the save, a field that you leave out shows the entities of the stored entity. Appending a stored `Mark` to such a list raises `IncorrectUsageError`. The save drops the entities that the field shows, together with any edit you made to them. The save checks the invariants without the dropped entities, and raises `ValidationError` when an invariant fails.

Assigning the stored object back to a single-child field before the save keeps its row and the entities enclosed in it. Assigning a copy that you load through the entity's own repository also keeps the row. The save writes the field values of the copy only when you edited the copy. An unedited copy with older values leaves the row as it is, and the aggregate in memory shows the older values.

The save does not compare the entities in that copy with the stored ones. An entity stored after the copy was loaded stays stored, and the save does not restore an entity deleted since then. The save raises `ObjectNotFoundError` when you edited an entity in the copy and its row was deleted after the copy was loaded.

### Event-sourced aggregates rebuild their entities from events.

An aggregate with `event_sourced=True` gets its state from events, so its child entity fields behave differently:

- Child entity fields start empty when event replay begins. Only the `@apply` handlers that process the relevant events fill them.
- There are no database-level foreign keys or joins. Protean rebuilds the aggregate's entire state, including its entities, from its event stream.
- Cross-aggregate references by identity work the same way as in standard aggregates.

## Persistence

Protean always saves and loads data as whole aggregates. Each aggregate loads and manages the objects within its cluster.

### Aggregates persist data with the help of Repositories.

Aggregates are persisted and retrieved with the help of [repositories](https://docs.proteanhq.com/dev/concepts/building-blocks/repositories/index.md). Repositories are collection-oriented - they mimic how a collection data type, like list, dictionary, and set, would work. Repositories can be augmented with custom methods to perform business queries.

### Aggregates are transaction boundaries.

All changes to aggregates are performed within a transaction. This means that all objects in the aggregates cluster are enclosed in a single transaction during persistence. This also means that all objects within an aggregate cluster are kept together in the same persistence store.

### Aggregates have configurable entity limits.

A collection loads through a query on its child entity, so the child entity's `limit` class keyword caps it, at **100** entities by default. A collection with more rows than the cap loads only the first rows up to the cap, and raises no error. If you expect a collection to routinely exceed this limit, rethink your aggregate boundary. One approach is to split the aggregate into multiple aggregates, or to promote the underlying entity to an aggregate by itself. You can also set `limit=None` on the child entity to remove the cap entirely.

______________________________________________________________________

## Next steps

For practical details on defining and using aggregates in Protean, see the guides:

- [Aggregates](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md): Declaring aggregates, adding fields and child entities, and choosing how Protean stores them.
- [Mutating Aggregates](https://docs.proteanhq.com/dev/guides/domain-behavior/aggregate-mutation/index.md): Changing state in a method, and changing an event-sourced aggregate.
- [Status Transitions](https://docs.proteanhq.com/dev/guides/domain-behavior/status-transitions/index.md): Declaring the states a field may move between.

Not sure whether your concept should be an aggregate, entity, or value object?

- [Choosing Element Types](https://docs.proteanhq.com/dev/concepts/building-blocks/choosing-element-types/index.md): Decision guide with checklists and flowcharts.

For design guidance:

- [Design Small Aggregates](https://docs.proteanhq.com/dev/patterns/design-small-aggregates/index.md): Why smaller aggregates lead to better systems.
- [Encapsulate State Changes](https://docs.proteanhq.com/dev/patterns/encapsulate-state-changes/index.md): Protecting aggregate internals with controlled mutation.
- [Factory Methods for Aggregate Creation](https://docs.proteanhq.com/dev/patterns/factory-methods-for-aggregate-creation/index.md): Encapsulating complex construction logic.
- [Model Aggregate Lifecycle as a State Machine](https://docs.proteanhq.com/dev/patterns/aggregate-state-machines/index.md): Explicit states and guarded transitions.
- [Organize by Domain Concept](https://docs.proteanhq.com/dev/patterns/organize-by-domain-concept/index.md): Structuring code around domain concepts rather than technical layers.
- [One Aggregate Per Transaction](https://docs.proteanhq.com/dev/patterns/one-aggregate-per-transaction/index.md): Keeping transaction boundaries clean.
