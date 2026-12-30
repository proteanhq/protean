# Define Domain Elements

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to model your business concepts as domain elements: aggregates,
entities, value objects, events, and the relationships between them.

For the conceptual foundations behind these patterns, see
[Building Blocks](../../concepts/building-blocks/index.md).

## Guides in this section

### [Aggregates](./aggregates.md)

Define your aggregates: coarse-grained root entities that encapsulate business
logic, enforce invariants, and define transaction boundaries. Start here when
modeling a new domain concept.

### [Entities](./entities.md)

Add child objects with unique identity inside an aggregate. Entities are
always accessed through their parent aggregate and share its lifecycle.

### [Value Objects](./value-objects.md)

Model immutable descriptive concepts like Money, Email, or Address. Value
objects are defined by their attributes and have no identity. You embed them
within aggregates or entities.

### [Fields](./fields.md)

Declare attributes on your domain elements. Pick the right field type,
make fields required, set defaults, constrain values, add custom
validation, and wire up relationships.

### [Declaring Indexes](./indexes.md)

Declare the indexes your aggregates and entities need for fast queries
(composite, unique, partial, and covering indexes) and render the DDL for
review or migration tooling.

### [Identity](./identity.md)

Configure how aggregate and entity identifiers are generated: UUIDs, integers,
user-supplied keys, or a custom function you write yourself.

### [Relationships](./relationships.md)

Connect an aggregate to its child entities by naming them in a field's annotation.
Express one-to-one, one-to-many, and cross-aggregate references.

### [Events](./events.md)

Define domain events, immutable records of state changes that enable decoupled
communication between different parts of your system. Events can be processed
synchronously or asynchronously.

## Related

- [Fields Reference](../../reference/fields/index.md): All field types,
  annotations, and arguments.
- [Identity Reference](../../reference/domain-elements/identity.md): Every
  configuration option for identity strategies and types.
- [Choosing Element Types](../../concepts/building-blocks/choosing-element-types.md):
  Guidance on when to use an aggregate vs. entity vs. value object.
