# Aggregates

<span class="pathway-tag pathway-tag-ddd">DDD</span> <span class="pathway-tag pathway-tag-cqrs">CQRS</span> <span class="pathway-tag pathway-tag-es">ES</span>

DDD emphasizes representing domain concepts as closely as possible in code.
To accomplish this, DDD outlines a set of tactical patterns that we could use
to model the domain. Some domain concepts have a unique identity and change
continuously over a long period of time. You represent such concepts as
[Aggregates](#aggregates) and [Entities](./entities.md).

Aggregates are fundamental, coarse-grained building blocks of a domain model.
They are conceptual wholes - they enclose all behaviors and data of a distinct
domain concept. Aggregates are often composed of one or more Aggregate
Elements, that work together to codify the concept.

Traditional DDD calls the root entity of an aggregate the **Aggregate Root**,
because it composes and manages a cluster of objects. In Protean, the terms
***Aggregate*** and ***Aggregate Root*** are synonymous.

Aggregates are declared as a subclass of `Aggregate`:

```python hl_lines="10"
--8<-- "guides/domain-definition/001/domain.py:full"
```

In the example above, `Post` is defined as an Aggregate with two fields,
`name` and `created_on`, and registered with the `publishing` domain.

The [element bases](../../reference/domain-elements/element-bases.md#aggregate)
reference lists the class keywords of `Aggregate`.

## Fields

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

## Initialization

An aggregate can be initialized by passing field values as key-value pairs:

```python hl_lines="20"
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

You see an `id` attribute appear in the results. We discuss **identity**
deeply in the [identity](../../reference/domain-elements/identity.md) section.

---

!!! note "Advanced"
    The following section covers event-sourced aggregate initialization,
    relevant when using the [Event Sourcing](../pathways/event-sourcing.md) pathway.

### Event-Sourced Aggregates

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

## Inheritance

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


## Configuration

The [`Aggregate`](../../reference/domain-elements/element-bases.md#aggregate)
reference lists each option the class statement accepts.
[Removing a field from an event-sourced aggregate](../../reference/migration/v0-18.md#removing-a-field-from-an-event-sourced-aggregate-needs-reserved)
covers `reserved`.

### `abstract`

Marks an Aggregate as abstract if `True`. If abstract, the aggregate
cannot be instantiated and needs to be subclassed.

```python hl_lines="13"
--8<-- "guides/domain-definition/003/domain.py:full"
```

### `database`

Specifies the database that the aggregate is persisted in:

```python hl_lines="5-14 17"
--8<-- "guides/domain-definition/004/domain.py:full"
```

Protean requires at least one provider, named `default`, to be specified in the
configuration. When no provider is explicitly specified, Aggregate objects are
persisted into the default data store.
Refer to [Configuration](../../reference/configuration/index.md) for more details.

### `stream_category`

The [stream category](../../concepts/async-processing/stream-categories.md)
defines the logical grouping for all messages related to an aggregate:

```python
--8<-- "guides/domain-definition/aggregates/002/domain.py:aggregate"
```

By default, it is the snake_case version of the class name.

### `fact_events`

When set to `True`, Protean automatically generates a fact event
(containing the aggregate's full state) when a repository saves a change to the
aggregate. [Fact Events](../domain-behavior/raising-events.md#fact-events) lists
the changes that raise one. Fact events are written to a separate stream
(`<stream_category>-fact-<aggregate_id>`) and are useful for cross-context
integration where consumers need the complete state rather than individual
deltas.

```python
--8<-- "guides/domain-definition/aggregates/003/domain.py:aggregate"
```

See [Fact Events](../domain-behavior/raising-events.md#fact-events) and
the [Fact Events as Integration Contracts](../../patterns/fact-events-as-integration-contracts.md)
pattern for details.

### `limit`

The maximum number of records a query on this class returns by default
(default: `100`). Set to `None` or a negative value to remove the limit:

```python
--8<-- "guides/domain-definition/aggregates/004/domain.py:aggregates"
```

### `indexes`

Declares the indexes the persistence layer should create for the aggregate.
Pass a list of [`Index`](../../reference/domain-elements/indexes.md) objects, one
per query path beyond primary-key lookup (a uniqueness invariant, a composite
filter-plus-sort, a correlation lookup):

```python
--8<-- "guides/domain-definition/aggregates/005/domain.py:aggregate"
```

The portable options (composite, `desc`, `unique`) are honored by every SQL
adapter; partial (`where=`) and covering (`include=`) indexes are honored where
the dialect supports them. See the [Declaring Indexes](indexes.md) guide for the
full workflow and
[Index Aggregates for Query Paths](../../patterns/index-aggregates-for-query-paths.md)
for choosing what to index.

### `event_sourced`

When `True`, the aggregate's state is derived entirely from its event
stream rather than loaded from a database. Business methods must use
`raise_()` and `@apply` handlers instead of direct mutation. See the
[Event Sourcing pathway](../pathways/event-sourcing.md) for a complete
walkthrough. The old `is_event_sourced` spelling was removed in 0.19 and
raises `ConfigurationError`.

## Defaults from other fields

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

## Associations

Protean provides multiple options for linking an Aggregate to the Entities it encloses. Associations define relationships between the aggregate and its child entities, establishing clear parent-child hierarchies within aggregate boundaries.

For comprehensive documentation on relationships, see [Expressing Relationships](./relationships.md).

### One child entity {#hasone}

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

### A list of child entities {#hasmany}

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

### Bidirectional Relationships

Associations automatically create bidirectional relationships. Protean adds two fields to each child entity, the parent object and the parent's identity. It names them after the class whose field holds the child, such as `post` and `post_id`. You can navigate in both directions:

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

## Common Errors

| Exception | When it occurs |
|---|---|
| `ValidationError` | Field validation fails during construction or mutation (e.g. missing required field, value exceeds `max_length`). Contains a `messages` dict mapping field names to error lists. |
| `ValidationError` | An `@invariant.post` or `@invariant.pre` check raises a validation error. |
| `NotSupportedError` | Trying to instantiate an abstract aggregate directly. |
| `ConfigurationError` | Raising an event that is not associated with this aggregate (`part_of` mismatch). |
| `IncorrectUsageError` | Event-sourced aggregate raises or replays an event with no matching `@apply` handler. |
| `IncorrectUsageError` | Event-sourced aggregate, or one of its entities, declares `unique=True` on a field other than the identifier. |
| `IncorrectUsageError` | Event-sourced aggregate, or one of its entities, declares `Index(..., unique=True)`. Raised at `domain.init()`. |
| `IncorrectUsageError` | A concrete aggregate, or one of its entities, declares `unique=True` on a field that can hold a dict, or names one as a key in `Index(..., unique=True)`. Raised at `domain.init()`. See [`unique`](../../reference/fields/arguments.md#unique). |
| `IncorrectUsageError` | A concrete aggregate, or one of its entities, declares `unique=True` on a value object field, and a field of the value object that is not `@computed` accepts `None`, holds another value object, a dict, a list or a set, or is annotated `str` with no `max_length` or with a class whose `serializer` returns `str`. Raised at `domain.init()`. See [`unique`](../../reference/fields/arguments.md#unique). |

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
