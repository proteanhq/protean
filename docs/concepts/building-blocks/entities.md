# Entities

## Why Entities?

Not every concept in a domain stands on its own. An `OrderItem` only makes
sense within an `Order`; a `Reservation` belongs to a `Booking`. These objects
have their own identity, because you need to distinguish one line item from
another. But they don't control their own lifecycle, because their parent
creates, changes, and deletes them. If you modeled every identified object as
an independent aggregate, you'd lose the ability to enforce rules
that span the parent and its children (e.g. "an order's total must equal the
sum of its line items").

Entities are the answer: objects with unique, stable identity that live
*inside* an aggregate. The aggregate root controls their creation, mutation,
and deletion, ensuring that cross-object invariants are always satisfied.

Entities are similar to [Aggregates](./aggregates.md) in nature and
purpose. In fact, an Aggregate is nothing but an entity chosen to represent
the entire cluster.

Entities are mutable and encapsulate both state and behavior. They have
distinct identity. This identity remains consistent throughout
the life of the entity, regardless of changes to its attributes.

## Facts

### Entities have an identity. { data-toc-label="Identity" }
The primary characteristic of an entity is its unique identity, which
distinguishes it from other objects. This identity is independent of the
entity's attributes and remains constant throughout the entity's lifecycle.
In an airline domain, a passenger keeps the same identity across seat bookings
when their name or address changes.

### Entities are mutable. { data-toc-label="Mutability" }
Entities can change state over time while maintaining their identity.
This mutability is essential for modeling real-world objects that undergo
various state changes.

### Entities can contain other entities or value objects. { data-toc-label="Composition" }
Entities can hold other entities and [value objects](./value-objects.md), which
form hierarchies inside the boundaries of the aggregate. The aggregate controls
these nested objects as part of its lifecycle, and their values form part of the
overall state of the entity. Keep the whole graph small. If an aggregate becomes
too large, consider splitting it into smaller aggregates.

### Entities enforce business rules. { data-toc-label="Business Rules" }
Entities are responsible for ensuring that business rules and invariants are
upheld within their scope. They encapsulate the logic necessary to maintain
domain integrity.

### Entities in one domain can be value objects in another. { data-toc-label="Entity or Value Object?" }
Entities in one domain can be a [Value Object](./value-objects.md) in another.

For example, a seat is an Entity in the Theatre domain if the theatre allocate
seat numbers to patrons. If visitors are not allotted specific seats, then a
seat can be considered a ValueObject, as one seat can be exchanged with another.

### Aggregates handle entity persistence.  { data-toc-label="Persistence" }
Entities are persisted and retrieved through their aggregates. You should not
query or update entities directly, because that skips the aggregate's invariant
checks. The entity can then end up in an invalid state.

In a state-stored aggregate, each entity type gets its own table or index on every
provider, with a reference back to its parent. The aggregate's repository saves each entity
through the entity's own repository, in the aggregate's transaction. A child
list loads its entities with a query on that table or index.

An event-sourced aggregate stores no entity rows. Protean
[rebuilds its entities from events](./aggregates.md#event-sourced-aggregates-rebuild-their-entities-from-events).

### Entities track what the next save has to do. { data-toc-label="Lifecycle State" }
Protean records whether each entity is new, persisted, changed or destroyed. The
save of a state-stored aggregate reads that state to insert a new entity's row and update a
changed one. Protean sets the state on each change and each save, so your code
never does. The [`state_`][protean.Entity.state_] property lists
the states.

### Entities are related through associations. { data-toc-label="Associations" }
Associations define how entities are connected. The aggregate typically
controls these associations, so it can keep them consistent and intact.

---

## Next steps

For practical details on defining and using entities in Protean, see the guide:

- [Entities](../../guides/domain-definition/entities.md): Declaring entities, enforcing their rules, saving them and linking them to their aggregate.

Not sure whether your concept should be an entity, aggregate, or value object?

- [Choosing Element Types](./choosing-element-types.md): Decision guide with checklists and flowcharts.

For design guidance:

- [Design Small Aggregates](../../patterns/design-small-aggregates.md): Drawing the right boundaries between aggregates and entities.
- [Encapsulate State Changes](../../patterns/encapsulate-state-changes.md): Protecting internals with controlled mutation.
