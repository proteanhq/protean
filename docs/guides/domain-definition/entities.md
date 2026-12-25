# Entities

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Aggregates cluster multiple domain elements together to represent a concept.
They are usually composed of two kinds of elements - those with unique
identities (**Entities**) and those without (**Value Objects**).

Entities represent unique objects in the domain model just like Aggregates, but
they don't own the lifecycle of other objects. Just like Aggregates, Entities
are identified by unique identities that remain the same throughout their life.
Their attributes or values do not define them. For example, a passenger in the
airline domain is an Entity. The passenger's identity remains the same
across multiple seat bookings, even if her profile information (name, address,
etc.) changes over time.

!!!note
    In Protean, Aggregates are actually entities that have taken on the
    additional responsibility of managing the lifecycle of one or more
    related entities.

## Definition

An Entity is a class that subclasses `Entity`:

```python hl_lines="13-14"
--8<-- "guides/domain-definition/007/domain.py:full"
```

An Entity has to be associated with an Aggregate. When `domain.init()`
registers an entity declared with no `part_of`, it raises
`IncorrectUsageError`:

```text
protean.exceptions.IncorrectUsageError: Entity `Comment` needs to be associated with an Aggregate
```

An Entity cannot directly enclose an Aggregate. Trying to do so will
throw `IncorrectUsageError`.

However, entities *can* enclose other entities using `HasOne` and `HasMany`
relationships, as described in the [Associations](#associations) section below.

## Configuration

The [`Entity`](../../reference/domain-elements/element-bases.md#entity)
reference lists each option. A class statement such as
`class LineItem(Entity, part_of=Order):` takes an option as a class keyword. An
inner `class Meta:` raises `ConfigurationError`.

### `indexes`

Declares indexes for the entity's own table, using the same
[`Index`](../../reference/domain-elements/indexes.md) declarations as
aggregates:

```python
--8<-- "guides/domain-definition/entities/001/domain.py:indexes"
```

See [Declaring Indexes](indexes.md) for the full workflow.

## Custom Database Models

Protean builds the entity's database model from its fields. To control the
mapping yourself, declare your own model as
`class <Model>(DatabaseModel, part_of=<Entity>):`, as described in
[Database Models](../change-state/database-models.md).

## Sharing Fields Through a Base Class

To share fields and behavior between entities, declare a base class with
`abstract=True` and declare each concrete subclass on the `Entity` base with
`part_of`:

```python
--8<-- "guides/domain-definition/entities/002/domain.py:base_class"
```

An abstract entity needs no `part_of` and gets no table of its own. Creating an
instance of it raises `NotSupportedError`. The class statement adds no `id`
field to the base, so each concrete subclass gets its own `id` after its own
fields.

## Entity Lifecycle

Protean tracks the lifecycle state of every entity instance internally. The
state determines what happens when the aggregate is persisted:

| State | Property | Meaning |
|---|---|---|
| **New** | `_state.is_new` | Freshly constructed, not yet persisted. Inserted when the aggregate is next persisted with `repository.add()`. |
| **Persisted** | `_state.is_persisted` | Loaded from or saved to the database. No pending changes. |
| **Changed** | `_state.is_changed` | Modified since last persistence. Updated when the aggregate is next persisted with `repository.add()`. |
| **Destroyed** | `_state.is_destroyed` | Marked for deletion. Deleted when the aggregate is next persisted with `repository.add()`. |

State transitions happen automatically. You don't need to set the state
yourself. Creating an entity marks it as *new*; modifying an attribute marks it
as *changed*; removing it from a collection marks it as *destroyed*; persisting
the aggregate marks surviving entities as *persisted*.

## Raising Events from Entities

An entity can call `raise_()`, and Protean registers the event on the aggregate
root, as
[Raising Events from Entities](../domain-behavior/raising-events.md#raising-events-from-entities)
shows.

## Invariants

Entities support the same invariant mechanism as aggregates. Use
`@invariant.post` to enforce rules that must always hold:

```python
--8<-- "guides/domain-definition/entities/004/domain.py:invariant"
```

Protean first checks an entity's `post` invariants when the entity joins its
aggregate. While the aggregate holds the entity, it checks the entity's `pre`
and `post` invariants on every later change in the aggregate. An entity you build on its own runs its field
checks and `Status` transitions only. Entity invariants work alongside aggregate-level invariants. Both
must pass for the aggregate cluster to be in a valid state. See
[Entities Built on Their Own](../domain-behavior/invariants.md#entities-built-on-their-own)
for details.

## Defaults from other fields

Compute a default that depends on other fields in a factory classmethod, by the
rule in [Defaults from other fields](./aggregates.md#defaults-from-other-fields)
in the aggregates guide:

```python
--8<-- "guides/domain-definition/entities/005/domain.py:factory"
```

`OrderItem.for_product(product_name="Widget", quantity=3, unit_price=Decimal("2.5"))`
sets `line_total` to `Decimal("7.5")`.

## Persistence

Entities are always persisted as part of their parent aggregate's
transaction. On every provider, each entity type gets its own table or index,
with a reference back to its parent. The repository saves each entity
through the entity's own repository, and a `HasMany` field loads its entities
with a query on that table or index.

You never persist an entity directly, always persist through the aggregate's
repository:

```python
# fragment
--8<-- "guides/domain-definition/entities/006/domain.py:persist"
```

## Constructing from Value Objects

When commands and events carry entity data as value objects (see
[Projecting Entities into Value Objects](./value-objects.md#projecting-entities-into-value-objects)),
use the `from_value_object()` classmethod to convert them back:

```python
--8<-- "guides/domain-definition/entities/007/domain.py:place_order"
```

The conversion itself needs no handler. With `OrderItem` as defined above:

```python
# fragment
--8<-- "guides/domain-definition/entities/007/domain.py:conversion"
```

`from_value_object()` calls `vo.to_dict()` and constructs an entity instance.
Protean strips identity fields with `None` values, so the auto-generated
defaults apply. This means each converted entity gets a fresh identity rather
than failing validation.

## Associations

Entities can enclose other entities within them using `HasOne` and `HasMany` relationships, similar to aggregates. Additionally, entities automatically receive `Reference` fields that establish inverse relationships to their parent aggregate.

### Automatic Reference Fields

When an entity is associated with an aggregate, Protean automatically creates a `Reference` field that points back to the parent:

```python
--8<-- "guides/domain-definition/entities/008/domain.py:automatic_reference"
```

### Explicit Reference Fields

You can also define the reference field yourself, for example to rename its
shadow field, the attribute that holds the parent's identity. Tell the
aggregate's `HasMany` about the new name with `via`:

```python
--8<-- "guides/domain-definition/entities/009/domain.py:explicit_reference"
```

A `Reference` field points to the entity's parent: the aggregate root, or the
parent entity when the entity is nested. To link to a different aggregate,
store its identity in an `Identifier` field.

### Navigation Between Entities

Reference fields enable navigation from child entities back to their parent aggregate:

```python
# fragment
--8<-- "guides/domain-definition/entities/006/domain.py:navigation"
```

For comprehensive relationship documentation, see [Expressing Relationships](./relationships.md) and [Association Fields](../../reference/fields/association-fields.md).

## Common Errors

| Exception | When it occurs |
|---|---|
| `IncorrectUsageError` | Entity defined without `part_of`; every entity must be associated with an aggregate. |
| `IncorrectUsageError` | Entity's `part_of` names a class that is neither an aggregate nor an entity. |
| `ValidationError` | Field validation fails during construction (e.g. missing `required` field). Contains a `messages` dict. |
| `ValidationError` | An `@invariant.post` check on the entity fails when the entity joins its aggregate, or on a later change in that aggregate. |
| `ConfigurationError` | An unknown option is passed as a class keyword on the `Entity` base, or the entity declares an inner `class Meta:`. |
| `ConfigurationError` | Entity raises an event not associated with its aggregate root (`part_of` mismatch). |

---

!!! seealso "See also"
    **Concept overview:** [Entities](../../concepts/building-blocks/entities.md): What entities are and how they relate to aggregates.

    **Decision guidance:** [Choosing Element Types](../../concepts/building-blocks/choosing-element-types.md): When to use an entity vs. an aggregate vs. a value object.

    **Related guides:**

    - [Invariants](../domain-behavior/invariants.md): Enforcing business rules on entities and aggregates.
    - [Raising Events](../domain-behavior/raising-events.md): How entities raise events through their aggregate root.
    - [Expressing Relationships](./relationships.md): Full relationship and association documentation.

    **Patterns:**

    - [Design Small Aggregates](../../patterns/design-small-aggregates.md): Drawing the right boundaries between aggregates and entities.
    - [Encapsulate State Changes](../../patterns/encapsulate-state-changes.md): Named methods for controlled mutation.
