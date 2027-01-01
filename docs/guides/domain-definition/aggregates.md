# Aggregates

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

Here is how to declare an aggregate, give it fields and child entities, and choose
how Protean stores it. To learn what an aggregate is and why every change goes
through its root, see [Aggregates](../../concepts/building-blocks/aggregates.md).

## Declare an aggregate

Subclass `Aggregate`:

```python hl_lines="10"
--8<-- "guides/domain-definition/001/domain.py:full"
```

In the example above, `Post` is defined as an Aggregate with two fields,
`name` and `created_on`, and registered with the `publishing` domain.

The [element bases](../../reference/domain-elements/element-bases.md#aggregate)
reference lists the class keywords of `Aggregate`.

## Add fields

Aggregates enclose a number of fields and associate behaviors with them to
represent a domain concept.

```python hl_lines="11-12"
--8<-- "guides/domain-definition/001/domain.py:full"
```

Here, `Post` aggregate has two fields:

- `name`, a `str` field
- `created_on`, a `datetime.date` field

You can configure each field with options, such as `max_length` on a `str`
field. A bare annotation, such as `name: str`, declares a mandatory field. You can also set how Protean persists the field,
such as a column name in a [database model](../change-state/database-models.md).

The [Data Fields](../../reference/fields/index.md) section lists every field
Protean offers, with its options.

## Create an aggregate

An aggregate can be initialized by passing field values as key-value pairs:

```python hl_lines="19"
--8<-- "guides/domain-definition/002/domain.py:full"
```

This would output something like:

```json
{
    "name": "My First Post",
    "created_on": "2024-01-01",
    "id": "d42d695a-0b9b-4c4f-b8c0-c122f67e4e58"
}
```

Protean adds the `id` attribute. [Identity](identity.md) shows how to declare an
identifier of your own.

---

!!! note "Advanced"
    The following section covers event-sourced aggregate initialization,
    relevant when using the [Event Sourcing](../pathways/event-sourcing.md) pathway.

### Create an event-sourced aggregate

For **event-sourced aggregates**, the standard constructor is typically not
used in business methods. Instead, factory methods use `_create_new()` to
create a blank aggregate with auto-generated identity, then raise a
creation event whose `@apply` handler populates the remaining state:

```python
# fragment
--8<-- "guides/domain-definition/aggregates/001/domain.py:aggregate"
```

A blank aggregate holds each constant default and an empty collection for each
`list`, `set` or `dict` factory. The creation event's `@apply` handler sets the
identifier and every other initial value. The same handler runs during both live creation and event
replay. See the [Event Sourcing
pathway](../pathways/event-sourcing.md) for a complete walkthrough.

A `timestamp(on=...)` field on an event-sourced aggregate or its entities
takes its value from the applied event's `headers.time`. Protean sets the
aggregate's time fields before each `@apply` method runs, so a replay
restores the same times. The constructor refuses a time value, and only an
`@apply` method may assign one. A read of a time field that holds no value,
such as before the first event, raises `IncorrectUsageError`.
See [timestamp](../../reference/fields/simple-fields.md#timestamp) for the
full rules.

## Share fields through a base class

Often, you may want to have common attributes across aggregates in your domain.
`created_at` and `updated_at` are great examples. You can declare these common
attributes in a base aggregate and inherit it in concrete classes:

```python hl_lines="9-10 14-15"
--8<-- "guides/domain-definition/003/domain.py:full"
```

Notice that the `TimeStamped` class has been marked `abstract=True`. This is
optional, but considered good practice, because in this example, `TimeStamped`
will not be instantiated by itself. Its explicit purpose is to serve as a base
class for other aggregates.

!!!note
    You will see further on that it is possible to generate database schema
    definitions automatically from `Aggregate` and `Entity` elements. Marking
    a class as `abstract` also has the benefit that database schema definitions
    will not be generated accidentally.

The `User` aggregate will inherit the two fields from the parent `TimeStamped`
class:

```shell
>>> from protean.utils.reflection import declared_fields
>>> list(declared_fields(User))
['created_at', 'updated_at', 'name', 'timezone', 'id']
```

---

## Store the aggregate in another database

Name an entry of `[databases]` with the `database` keyword:

```python hl_lines="5-14 17"
--8<-- "guides/domain-definition/004/domain.py:full"
```

An aggregate with no `database` keyword goes to the `default` database, which every
configuration needs. See
[Configuration](../../reference/configuration/index.md#databases).

## Name the stream category

Set the [stream category](../../concepts/async-processing/stream-categories.md)
of the aggregate's events and commands with `stream_category`:

```python
--8<-- "guides/domain-definition/aggregates/002/domain.py:aggregate"
```

## Raise fact events

Set `fact_events=True` to raise an event that carries the full state of the
aggregate when a repository saves a change:

```python
--8<-- "guides/domain-definition/aggregates/003/domain.py:aggregate"
```

[Fact Events](../domain-behavior/raising-events.md#fact-events) lists the
changes that raise one and names the stream it goes to. The
[Fact Events as Integration Contracts](../../patterns/fact-events-as-integration-contracts.md)
pattern covers when to use them.

## Change the query limit

Set the number of records that a query returns by default with `limit`. `None`
removes the limit:

```python
--8<-- "guides/domain-definition/aggregates/004/domain.py:aggregates"
```

## Declare indexes

Pass a list of [`Index`](../../reference/domain-elements/indexes.md) objects, one
per query path beyond primary-key lookup, such as a uniqueness invariant, a
composite filter and sort, or a correlation lookup:

```python
--8<-- "guides/domain-definition/aggregates/005/domain.py:aggregate"
```

[Declaring Indexes](indexes.md) gives the steps for each kind of index, and
[Index Aggregates for Query Paths](../../patterns/index-aggregates-for-query-paths.md)
covers what to index.

## Store the aggregate as events

Set `event_sourced=True`. Change state with `raise_()` and `@apply` handlers, and
never assign a field in a business method. The
[Event Sourcing pathway](../pathways/event-sourcing.md) walks through a complete
aggregate.
[Evolution-aware classification](../../reference/compatibility/index.md#evolution-aware-classification)
states how to remove a field from an event-sourced aggregate with the `reserved`
keyword.

## Compute a default from other fields {#defaults-from-other-fields}

When an attribute's default depends on other attribute values, compute it
in a factory classmethod named after the domain action. The factory takes
the derived attribute as an optional argument. It computes the value only
when the argument is `None`, and returns `cls(...)`:

```python
--8<-- "guides/domain-definition/aggregates/006/domain.py:aggregate"
```

`Invoice.issue(subtotal=100.0)` rounds the computed total to two decimals
and sets `total` to `110.0`.
`Invoice.issue(subtotal=100.0, total=50.0)` keeps `50.0`. The `is None`
check keeps a given `0.0` as well, where a truthiness check would replace
it. The computed value reaches the constructor as an ordinary argument, so
field validation and invariants check it. The constructor computes nothing:
`Invoice(subtotal=100.0)` leaves `total` empty. Entities, value objects and
projections use the same factory form.

## Link child entities

Name the child entity in a field's annotation.
[Expressing Relationships](./relationships.md) gives the steps for changing,
moving and limiting the children.

### Hold one child entity {#hasone}

A field annotated with a child entity links the aggregate to one child. In the
example below, `stats: "Statistic | None" = None` lets a `Post` hold at most one
`Statistic`.

```python hl_lines="18 22-24"
--8<-- "guides/domain-definition/008/domain.py:full"
```

```shell
In [1]: post = Post(title='Foo')

In [2]: post.stats = Statistic(likes=10, dislikes=1)

In [3]: current_domain.repository_for(Post).add(post)
```

### Hold a list of child entities {#hasmany}

A field annotated with a list of a child entity links the aggregate to many
children. `default_factory=list` lets a `Post` start with no comments:

```python hl_lines="19 27-29"
--8<-- "guides/domain-definition/008/domain.py:full"
```

Below is an example of adding multiple comments to the domain defined above:

```shell
In [1]: from protean import current_domain

In [2]: post = Post(title='Foo')

In [3]: comment1 = Comment(content='bar')

In [4]: comment2 = Comment(content='baz')

In [5]: post.comments.extend([comment1, comment2])

In [6]: current_domain.repository_for(Post).add(post)
Out[6]: <Post: Post object (id: 19031285-6e27-4b7e-8b06-47ba6766208a)>

In [7]: post.to_dict()
Out[7]:
{'title': 'Foo',
 'created_at': '2024-05-06T14:29:22.946329+00:00',
 'stats': None,
 'comments': [{'content': 'bar', 'added_at': None, 'id': 'af238f7b-5225-41fc-ae37-36cd4cface66'},
  {'content': 'baz', 'added_at': None, 'id': '5b7fa5ad-7b64-4194-ade7-fb7a4b3a8a15'}],
 'id': '19031285-6e27-4b7e-8b06-47ba6766208a',
 '_version': 0}
```

### Navigate between parent and child

Protean adds two fields to each child entity, the parent object and the parent's identity. It names them after the class whose field holds the child, such as `post` and `post_id`. You can navigate in both directions:

```shell
# Navigation from parent to child
In [8]: post = current_domain.repository_for(Post).get(post.id)
In [9]: post.comments
Out[9]: [<Comment: Comment object (...)>, <Comment: Comment object (...)>]

# Navigation from child to parent
In [10]: comment = post.comments[0]
In [11]: comment.post
Out[11]: <Post: Post object (id: e288ee30-e1d5-4fb3-94d8-d8083a6dc9db)>

# Access to foreign key value
In [12]: comment.post_id
Out[12]: 'e288ee30-e1d5-4fb3-94d8-d8083a6dc9db'
```

`comment.post` provides access to the full parent object, while the shadow field (`comment.post_id`) contains the foreign key value.

## Common errors

The [errors table](../../reference/domain-elements/element-bases.md#aggregate-errors)
lists the common exceptions from declaring, building or changing an aggregate.
[Errors at class creation](../../reference/domain-elements/element-bases.md#errors-at-class-creation)
lists the errors that an invalid declaration raises.

---

!!! seealso "See also"
    **Concept overview:** [Aggregates](../../concepts/building-blocks/aggregates.md): What aggregates are, their core properties, and why they matter.

    **Decision guidance:** [Choosing Element Types](../../concepts/building-blocks/choosing-element-types.md): When to use an aggregate vs. an entity vs. a value object.

    **Related guides:**

    - [Expressing Relationships](./relationships.md): Full relationship and association documentation.
    - [Invariants](../domain-behavior/invariants.md): Enforcing business rules and state guards.
    - [Raising Events](../domain-behavior/raising-events.md): Publishing domain events from aggregates.
    - [Repositories](../change-state/repositories.md): Persisting and retrieving aggregates.

    **Patterns:**

    - [Design Small Aggregates](../../patterns/design-small-aggregates.md): Why smaller aggregates lead to better systems.
    - [Encapsulate State Changes](../../patterns/encapsulate-state-changes.md): Protecting aggregate internals with controlled mutation.
    - [Factory Methods for Aggregate Creation](../../patterns/factory-methods-for-aggregate-creation.md): Encapsulating complex construction logic.
    - [Model Aggregate Lifecycle as a State Machine](../../patterns/aggregate-state-machines.md): Explicit states and guarded transitions.
    - [One Aggregate Per Transaction](../../patterns/one-aggregate-per-transaction.md): Keeping transaction boundaries clean.
