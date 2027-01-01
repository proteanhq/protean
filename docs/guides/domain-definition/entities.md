# Entities

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to declare an entity inside an aggregate, enforce its rules, save it
and convert it from a value object. To learn what an entity is and why its
aggregate controls it, see [Entities](../../concepts/building-blocks/entities.md).

## Declare an entity

Subclass `Entity`, and name its aggregate with `part_of`:

```python hl_lines="15-16"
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

However, entities *can* enclose other entities by naming them in a
field's annotation, as [Link an entity to its parent](#associations) shows.

The [`Entity`](../../reference/domain-elements/element-bases.md#entity)
reference lists each option. A class statement such as
`class LineItem(Entity, part_of=Order):` takes an option as a class keyword.

## Declare indexes

Pass `indexes` a list of [`Index`](../../reference/domain-elements/indexes.md)
objects for the entity's own table, as on an aggregate:

```python
--8<-- "guides/domain-definition/entities/001/domain.py:indexes"
```

[Declaring Indexes](indexes.md) gives the steps for each kind of index.

## Write the database model yourself

Protean builds the entity's database model from its fields. To control the
mapping yourself, declare your own model as
`class <Model>(DatabaseModel, part_of=<Entity>):`, as described in
[Database Models](../change-state/database-models.md).

## Share fields through a base class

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

## Raise an event from an entity

An entity can call `raise_()`, and Protean registers the event on the aggregate
root, as
[Raise an event from an entity](../domain-behavior/raising-events.md#raising-events-from-entities)
shows.

## Enforce an invariant

Entities support the same invariant mechanism as aggregates. Use
`@invariant.post` to enforce rules that must always hold:

```python
--8<-- "guides/domain-definition/entities/004/domain.py:invariant"
```

Protean first checks an entity's `post` invariants when the entity joins its
aggregate. While the aggregate holds the entity, it checks the entity's `pre`
and `post` invariants on every later change in the aggregate. An entity you build on its own runs its field
checks and status transitions only. Entity invariants work alongside aggregate-level invariants. Both
must pass for the aggregate cluster to be in a valid state. See
[Build an entity before its aggregate](../domain-behavior/invariants.md#entities-built-on-their-own)
for details.

## Compute a default from other fields {#defaults-from-other-fields}

Compute a default that depends on other fields in a factory classmethod, by the
rule in [Compute a default from other fields](./aggregates.md#defaults-from-other-fields)
in the aggregates guide:

```python
--8<-- "guides/domain-definition/entities/005/domain.py:factory"
```

`OrderItem.for_product(product_name="Widget", quantity=3, unit_price=Decimal("2.5"))`
sets `line_total` to `Decimal("7.5")`.

## Save an entity

Save the aggregate through its repository. The save stores the aggregate's entities
in the same transaction:

```python
# fragment
--8<-- "guides/domain-definition/entities/006/domain.py:persist"
```

## Build an entity from a value object {#constructing-from-value-objects}

When commands and events carry entity data as value objects (see
[Carry entity data in a value object](./value-objects.md#projecting-entities-into-value-objects)),
use the `from_value_object()` classmethod to convert them back:

```python
--8<-- "guides/domain-definition/entities/007/domain.py:order"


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

## Link an entity to its parent {#associations}

Entities can enclose other entities within them, similar to aggregates. Annotate a field with the child entity, such as `Shipment | None`, or with a list of it, such as `list[OrderItem]`. Protean adds the link from each entity back to its parent.

### Read the parent from an entity {#automatic-reference-fields}

When an entity is associated with an aggregate, Protean automatically adds a field that holds the parent object and a field that holds the parent's identity:

```python
--8<-- "guides/domain-definition/entities/008/domain.py:automatic_reference"
```

### Rename the shadow field

The shadow field is the attribute that holds the parent's identity. Name it with `via` on the aggregate's field:

```python
--8<-- "guides/domain-definition/entities/009/domain.py:explicit_reference"
```

The added link points to the entity's parent: the aggregate root, or the
parent entity when the entity is nested. To link to a different aggregate,
store its identity in a field of its own.

### Navigate from an entity to its aggregate

The added fields enable navigation from child entities back to their parent aggregate:

```python
# fragment
--8<-- "guides/domain-definition/entities/006/domain.py:navigation"
```

[Expressing Relationships](./relationships.md) gives the steps for changing, moving
and limiting child entities. [Association Fields](../../reference/fields/association-fields.md)
lists every option.

## Common errors

The [errors table](../../reference/domain-elements/element-bases.md#entity-errors)
lists the common exceptions from declaring, building or changing an entity.
[Errors at class creation](../../reference/domain-elements/element-bases.md#errors-at-class-creation)
lists the errors that an invalid declaration raises.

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
