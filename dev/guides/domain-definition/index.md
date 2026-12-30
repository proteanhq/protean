# Define Domain Elements

DDD CQRS ES

Here is how to model your business concepts as domain elements: aggregates, entities, value objects, events, and the relationships between them.

For the conceptual foundations behind these patterns, see [Building Blocks](https://docs.proteanhq.com/dev/concepts/building-blocks/index.md).

## Guides in this section

### [Aggregates](https://docs.proteanhq.com/dev/guides/domain-definition/aggregates/index.md)

Define your aggregates: coarse-grained root entities that encapsulate business logic, enforce invariants, and define transaction boundaries. Start here when modeling a new domain concept.

### [Entities](https://docs.proteanhq.com/dev/guides/domain-definition/entities/index.md)

Add child objects with unique identity inside an aggregate. Entities are always accessed through their parent aggregate and share its lifecycle.

### [Value Objects](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/index.md)

Model immutable descriptive concepts like Money, Email, or Address. Value objects are defined by their attributes and have no identity. You embed them within aggregates or entities.

### [Fields](https://docs.proteanhq.com/dev/guides/domain-definition/fields/index.md)

Declare attributes on your domain elements. Pick the right field type, make fields required, set defaults, constrain values, add custom validation, and wire up relationships.

### [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md)

Declare the indexes your aggregates and entities need for fast queries (composite, unique, partial, and covering indexes) and render the DDL for review or migration tooling.

### [Identity](https://docs.proteanhq.com/dev/guides/domain-definition/identity/index.md)

Configure how aggregate and entity identifiers are generated: UUIDs, integers, user-supplied keys, or a custom function you write yourself.

### [Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md)

Connect an aggregate to its child entities by naming them in a field's annotation. Express one-to-one, one-to-many, and cross-aggregate references.

### [Events](https://docs.proteanhq.com/dev/guides/domain-definition/events/index.md)

Define domain events, immutable records of state changes that enable decoupled communication between different parts of your system. Events can be processed synchronously or asynchronously.

## Related

- [Fields Reference](https://docs.proteanhq.com/dev/reference/fields/index.md): All field types, annotations, and arguments.
- [Identity Reference](https://docs.proteanhq.com/dev/reference/domain-elements/identity/index.md): Every configuration option for identity strategies and types.
- [Choosing Element Types](https://docs.proteanhq.com/dev/concepts/building-blocks/choosing-element-types/index.md): Guidance on when to use an aggregate vs. entity vs. value object.
