# Expressing Relationships

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to hold child entities in an aggregate, change and find them, and refer
to another aggregate. To learn how an aggregate loads, saves and deletes the objects
it holds, see
[Object Graphs](../../concepts/building-blocks/aggregates.md#object-graphs).

## Hold one child entity {#one-to-one-hasone}

Annotate a field with the child entity, such as `BlogSettings | None`. The
aggregate then holds at most one instance of that entity. This guide calls the
field a single-child field:

```python
--8<-- "guides/domain-definition/relationships/001/domain.py:aggregate"
```

Assign the child directly, as in `blog.settings = BlogSettings(...)`.

A child declared later in the module goes in quotes. Protean resolves the name
when the domain initializes.

## Hold a list of child entities {#one-to-many-hasmany}

Annotate a field with a list of the child entity, such as `list[Comment]`. This
guide calls the field a child list:

```python
--8<-- "guides/domain-definition/relationships/002/domain.py:aggregate"
```

## Require a child or make it optional {#child-entity-annotations}

The annotation and the default set whether a child is required. This order needs at
least one item, and its shipment and notes are optional:

```python
--8<-- "guides/domain-definition/relationships/010/domain.py:aggregate"
```

- To require at least one child in a list, declare the field with no default. The
  constructor, an assignment and a list call such as `items.remove(item)` each
  raise `ValidationError` when the list would be empty.
- To make a list optional, set `field(default_factory=list)`.
- To make a single child optional, write `Shipment | None = None`.

Pass the required children when you create the order:

```python
# fragment
--8<-- "guides/domain-definition/relationships/010/domain.py:usage"
```

The [association fields reference](../../reference/fields/association-fields.md#child-entity-annotations)
lists every form of the annotation, the `field()` options a child field takes and
the declarations that raise.

## Embed a value object

Annotate a field with the value object class. Protean stores the value object inline
with the parent, with no identity or table of its own:

```python
--8<-- "guides/domain-definition/relationships/009/domain.py:aggregate"
```

The [Value Objects](./value-objects.md) guide shows how to define a value object and
assign it.

## Name the link to the parent {#the-via-parameter}

Protean adds the link to the child and names it after the parent. `Comment` declares
only its own data, and gets a `post_id` field:

```python
--8<-- "guides/domain-definition/relationships/003/domain.py:entity"
```

To give the link another name, pass `via` to `field()` on the parent:

```python
--8<-- "guides/domain-definition/relationships/004/domain.py:aggregate"
```

Protean stores the product's `sku` in `reviewed_sku` and loads a product's reviews by
that field. `Review` gets no `product_id` field. `review.product` reads
`reviewed_sku`, so a new value in it links the review to another product.

`via` can take any name that the child does not use. Here each `OrderItem` stores
the order's identity in `order_number`:

```python
--8<-- "guides/domain-definition/relationships/005/domain.py:entity"
```

When two fields of one aggregate hold the same child type, give one of them a `via`,
so that each field has its own link. The domain raises `IncorrectUsageError` at init
when the two share a link. A new child stores the parent's identity in the link of
the field you add it to.

## Add, remove and find children {#auto-generated-helper-methods}

Use list code. This example calls `append()`, `extend()` and `remove()` on
`post.comments`, and filters it with a list comprehension:

```python
--8<-- "guides/domain-definition/relationships/002/domain.py:helpers"
```

The [list operations table](../../reference/fields/association-fields.md#list-operations)
gives the effect of each operation and the errors it raises.

- To add or remove children inside a loop, loop over a copy, as in
  `for comment in list(post.comments)`. Each list call changes the list in place.
- To make several changes and run the invariants once at the end, wrap the calls in
  [`atomic_change`](../domain-behavior/invariants.md#atomic-changes).
- To read the children in order, call `sorted(post.comments, key=...)`. A database
  stores no order for them.

A save that adds or removes a child in a child list advances the aggregate's version.
When two callers load the same aggregate and each adds a child, the second save
raises `ExpectedVersionError`. A command or event handler
[retries the conflict](../server/error-handling.md#version-conflict-auto-retry)
by default.

## Read the parent from a child {#bidirectional-navigation}

Protean adds two fields to each child entity:

- `comment.post` holds the parent object. Protean names it after the class whose
  field holds the entity.
- `comment.post_id` holds the parent's identity. It is a shadow field, because no
  class declares it.

Read the children from the parent, and the parent from a child:

```python
--8<-- "guides/domain-definition/relationships/002/domain.py:navigation"
```

A child that declares `post` or `post_id` itself raises `IncorrectUsageError`.
Remove the declared field, or rename it when it holds other data.

## Build a child entity from a dictionary

A child entity field takes entity objects. Build one from a plain dictionary with
`from_dict`:

```python
# fragment
--8<-- "guides/domain-definition/relationships/006/domain.py:dict"
```

An assigned dictionary raises `ValidationError`:

```python
# fragment
post.stats = {"likes": 10, "dislikes": 1}
# ValidationError: {'stats': ['Expected a Statistic object and got a dict. Build it with Statistic.from_dict(...).']}
```

To build an aggregate and its children from one nested dictionary, call
[`from_dict`](../../reference/domain-elements/object-model.md#from_dict) on the
aggregate.

## Limit the children {#association-constraints}

Set `min_length` and `max_length` on a child list to state the fewest and the most
children it holds.

Write an aggregate invariant for a rule that the annotation and `field()` cannot
state. This order refuses two items for the same product:

```python
# fragment
--8<-- "guides/domain-definition/relationships/007/domain.py:aggregate"
```

## Refer to another aggregate {#cross-aggregate-references}

Store the identity of the other aggregate in a simple field, such as one annotated
`str`. A field annotated with an aggregate class raises `IncorrectUsageError`:

```python
# fragment
--8<-- "guides/domain-definition/relationships/008/domain.py:aggregates"
```

Load the other aggregate through its repository when you need it:

```python
# fragment
--8<-- "guides/domain-definition/relationships/008/domain.py:load"
```

To update one aggregate after another changes, raise a
[domain event](../domain-behavior/raising-events.md).

## Give an entity's data to another aggregate {#entities-of-another-aggregate}

An entity that has joined an aggregate
[belongs to that aggregate object](../../reference/fields/association-fields.md#entities-of-another-aggregate),
and another aggregate refuses it. Build a new entity for the second aggregate:

1. Remove the entity from the first aggregate.
2. Build a new entity from its values, without its identity. Build a new entity for
   each enclosed entity too.
3. Add the new entity to the second aggregate.

## Move an entity to another parent {#entities-saved-under-another-parent}

You can take a stored entity out of one parent and assign it to a single-child field of
another parent in the same aggregate. A parent in another aggregate
[refuses the entity](../../reference/fields/association-fields.md#entities-of-another-aggregate). The save of the aggregate
stores the entity under the new parent, with the entities enclosed in it.

The assignment replaces or clears the entity's link to the old parent, except when the
new parent is of a different class and uses another link field. An entity that keeps
the old link can lose its row in the save, or load under both parents. The result
depends on which of the two parents the save reaches first. Set the old link to
`None` before the save, and the entity keeps its row.

To move a stored entity into a child list of another parent in the same
aggregate, save the aggregate between the two steps:

1. Remove the entity from its old parent.
2. Save the aggregate. The save deletes the row of the entity.
3. Add the entity to the new parent.
4. Save the aggregate again. The save stores the entity with the entities enclosed in
   it.

Without the save in step 2, the last save raises `ValidationError` when it reaches the
new parent before the old one, because the row of the entity still exists. To store
both changes together, run both saves in one `UnitOfWork`.

---

!!! seealso "See also"
    **Concept overview:** [Aggregates](../../concepts/building-blocks/aggregates.md): How aggregates define consistency boundaries that contain entities and value objects.

    **Related guides:**

    - [Entities](./entities.md): Define entities with identity within an aggregate.
    - [Value Objects](./value-objects.md): Embed immutable descriptive objects in aggregates.

    **Reference:**

    - [Association Fields](../../reference/fields/association-fields.md): Full API reference for child entity fields, their options and the link to the parent.

    **Patterns:**

    - [Design Small Aggregates](../../patterns/design-small-aggregates.md): Why smaller aggregates lead to better systems.
