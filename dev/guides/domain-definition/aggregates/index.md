# Aggregates

DDD CQRS ES

DDD emphasizes representing domain concepts as closely as possible in code. To accomplish this, DDD outlines a set of tactical patterns that we could use to model the domain. Some domain concepts have a unique identity and change continuously over a long period of time. You represent such concepts as [Aggregates](#aggregates) and [Entities](https://docs.proteanhq.com/dev/guides/domain-definition/entities/index.md).

Aggregates are fundamental, coarse-grained building blocks of a domain model. They are conceptual wholes - they enclose all behaviors and data of a distinct domain concept. Aggregates are often composed of one or more Aggregate Elements, that work together to codify the concept.

Traditional DDD calls the root entity of an aggregate the **Aggregate Root**, because it composes and manages a cluster of objects. In Protean, the terms ***Aggregate*** and ***Aggregate Root*** are synonymous.

Aggregates are declared as a subclass of `Aggregate`:

```
import datetime

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

publishing = Domain()


class Post(Aggregate):
    name: str | None = field(max_length=50, default=None)
    created_on: datetime.date | None = None
```

In the example above, `Post` is defined as an Aggregate with two fields, `name` and `created_on`, and registered with the `publishing` domain.

The [element bases](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#aggregate) reference lists the class keywords of `Aggregate`.

## Fields

Aggregates enclose a number of fields and associate behaviors with them to represent a domain concept.

```
import datetime

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

publishing = Domain()


class Post(Aggregate):
    name: str | None = field(max_length=50, default=None)
    created_on: datetime.date | None = None
```

Here, `Post` aggregate has two fields:

- `name`, a `str` field
- `created_on`, a `datetime.date` field

You can configure each field with options, such as `max_length` on a `str` field. A bare annotation, such as `name: str`, declares a mandatory field. You can also set how Protean persists the field, such as a column name in a [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md).

The [Data Fields](https://docs.proteanhq.com/dev/reference/fields/index.md) section lists every field Protean offers, with its options.

## Initialization

An aggregate can be initialized by passing field values as key-value pairs:

```
import datetime
import json

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

publishing = Domain(name="Publishing")


class Post(Aggregate):
    name: str | None = field(max_length=50, default=None)
    created_on: datetime.date | None = None


publishing.init()

with publishing.domain_context():
    post = Post(name="My First Post", created_on="2024-01-01")
    print(json.dumps(post.to_dict(), indent=4))
```

This would output something like:

```
{
    "name": "My First Post",
    "created_on": "2024-01-01",
    "id": "d42d695a-0b9b-4c4f-b8c0-c122f67e4e58"
}
```

You see an `id` attribute appear in the results. We discuss **identity** deeply in the [identity](https://docs.proteanhq.com/dev/reference/domain-elements/identity/index.md) section.

______________________________________________________________________

Advanced

The following section covers event-sourced aggregate initialization, relevant when using the [Event Sourcing](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md) pathway.

### Event-Sourced Aggregates

For **event-sourced aggregates**, the standard constructor is typically not used in business methods. Instead, factory methods use `_create_new()` to create a blank aggregate with auto-generated identity, then raise a creation event whose `@apply` handler populates the remaining state:

```
# fragment
class OrderPlaced(Event, part_of="Order"):
    order_id: str
    customer_name: str = field(max_length=150)


class Order(Aggregate, event_sourced=True):
    customer_name: str = field(max_length=150)
    status: str = field(max_length=20, default="PENDING")

    @classmethod
    def place(cls, customer_name):
        order = cls._create_new()
        order.raise_(
            OrderPlaced(
                order_id=str(order.id),
                customer_name=customer_name,
            )
        )
        return order

    @apply
    def when_placed(self, event: OrderPlaced):
        self.id = event.order_id
        self.customer_name = event.customer_name
        self.status = "PENDING"
```

A blank aggregate holds each constant default and an empty collection for each `list`, `set` or `dict` factory. The creation event's `@apply` handler sets the identifier and every other initial value. The same handler runs during both live creation and event replay. See the [Event Sourcing pathway](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md) for a complete walkthrough.

A `timestamp(on=...)` field on an event-sourced aggregate or its entities takes its value from the applied event's `headers.time`. Protean sets the aggregate's time fields before each `@apply` method runs, so a replay restores the same times. The constructor refuses a time value, and only an `@apply` method may assign one. A read of a time field that holds no value, such as before the first event, raises `IncorrectUsageError`. See [timestamp](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#timestamp) for the full rules.

## Inheritance

Often, you may want to have common attributes across aggregates in your domain. `created_at` and `updated_at` are great examples. You can declare these common attributes in a base aggregate and inherit it in concrete classes:

```
from datetime import UTC, datetime

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


def utc_now():
    return datetime.now(UTC)


class TimeStamped(Aggregate, abstract=True, auto_add_id_field=False):
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)


class User(TimeStamped, Aggregate):
    name: str | None = field(max_length=30, default=None)
    timezone: str | None = field(max_length=30, default=None)
```

Notice that the `TimeStamped` class has been marked `abstract=True`. This is optional, but considered good practice, because in this example, `TimeStamped` will not be instantiated by itself. Its explicit purpose is to serve as a base class for other aggregates.

Note

You will see further on that it is possible to generate database schema definitions automatically from `Aggregate` and `Entity` elements. Marking a class as `abstract` also has the benefit that database schema definitions will not be generated accidentally.

The `User` aggregate will inherit the two fields from the parent `TimeStamped` class:

```
>>> from protean.utils.reflection import declared_fields
>>> list(declared_fields(User))
['created_at', 'updated_at', 'name', 'timezone', 'id']
```

______________________________________________________________________

## Configuration

The [`Aggregate`](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#aggregate) reference lists each option the class statement accepts. [Removing a field from an event-sourced aggregate](https://docs.proteanhq.com/dev/reference/migration/v0-18/#removing-a-field-from-an-event-sourced-aggregate-needs-reserved) covers `reserved`.

### `abstract`

Marks an Aggregate as abstract if `True`. If abstract, the aggregate cannot be instantiated and needs to be subclassed.

```
from datetime import UTC, datetime

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


def utc_now():
    return datetime.now(UTC)


class TimeStamped(Aggregate, abstract=True, auto_add_id_field=False):
    created_at: datetime = field(default_factory=utc_now)
    updated_at: datetime = field(default_factory=utc_now)


class User(TimeStamped, Aggregate):
    name: str | None = field(max_length=30, default=None)
    timezone: str | None = field(max_length=30, default=None)
```

### `database`

Specifies the database that the aggregate is persisted in:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()
domain.config["databases"] = {
    "default": {
        "provider": "sqlite",
        "database_uri": "sqlite:///test.db",
    },
    "archive": {
        "provider": "sqlite",
        "database_uri": "sqlite:///archive.db",
    },
}


class User(Aggregate, database="archive"):
    name: str | None = field(max_length=30, default=None)
    email: str
    timezone: str | None = field(max_length=30, default=None)
```

Protean requires at least one provider, named `default`, to be specified in the configuration. When no provider is explicitly specified, Aggregate objects are persisted into the default data store. Refer to [Configuration](https://docs.proteanhq.com/dev/reference/configuration/index.md) for more details.

### `stream_category`

The [stream category](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md) defines the logical grouping for all messages related to an aggregate:

```
from protean import Aggregate, Domain

domain = Domain(name="Ordering")


class Order(Aggregate, stream_category="customer_orders"): ...


# Internally becomes: "ordering::customer_orders"
```

By default, it is the snake_case version of the class name.

### `fact_events`

When set to `True`, Protean automatically generates a fact event (containing the aggregate's full state) when a repository saves a change to the aggregate. [Fact Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/#fact-events) lists the changes that raise one. Fact events are written to a separate stream (`<stream_category>-fact-<aggregate_id>`) and are useful for cross-context integration where consumers need the complete state rather than individual deltas.

```
class Customer(Aggregate, fact_events=True):
    name: str | None = field(max_length=100, default=None)
    email: str | None = field(max_length=255, default=None)
```

See [Fact Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/#fact-events) and the [Fact Events as Integration Contracts](https://docs.proteanhq.com/dev/patterns/fact-events-as-integration-contracts/index.md) pattern for details.

### `limit`

The maximum number of records a query on this class returns by default (default: `100`). Set to `None` or a negative value to remove the limit:

```
class Product(Aggregate, limit=500): ...


class AuditLog(Aggregate, limit=None): ...
```

### `indexes`

Declares the indexes the persistence layer should create for the aggregate. Pass a list of [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) objects, one per query path beyond primary-key lookup (a uniqueness invariant, a composite filter-plus-sort, a correlation lookup):

```
from protean import Index, Q


class Order(
    Aggregate,
    indexes=[
        Index("email", unique=True),
        Index(
            "status",
            "priority",
            desc=("priority",),
            where=Q(status__in=["pending", "failed"]),
            name="ix_active",
        ),
    ],
):
    email: str = field(max_length=255)
    status: str = field(max_length=32, default="pending")
    priority: int = 0
```

The portable options (composite, `desc`, `unique`) are honored by every SQL adapter; partial (`where=`) and covering (`include=`) indexes are honored where the dialect supports them. See the [Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) guide for the full workflow and [Index Aggregates for Query Paths](https://docs.proteanhq.com/dev/patterns/index-aggregates-for-query-paths/index.md) for choosing what to index.

### `event_sourced`

When `True`, the aggregate's state is derived entirely from its event stream rather than loaded from a database. Business methods must use `raise_()` and `@apply` handlers instead of direct mutation. See the [Event Sourcing pathway](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md) for a complete walkthrough. The old `is_event_sourced` spelling was removed in 0.19 and raises `ConfigurationError`.

## Defaults from other fields

When an attribute's default depends on other attribute values, compute it in a factory classmethod named after the domain action. The factory takes the derived attribute as an optional argument. It computes the value only when the argument is `None`, and returns `cls(...)`:

```
class Invoice(Aggregate):
    subtotal: float
    tax_rate: float = 0.1
    total: float | None = None

    @classmethod
    def issue(
        cls, subtotal: float, tax_rate: float = 0.1, total: float | None = None
    ) -> "Invoice":
        if total is None:
            total = round(subtotal * (1 + tax_rate), 2)
        return cls(subtotal=subtotal, tax_rate=tax_rate, total=total)
```

`Invoice.issue(subtotal=100.0)` rounds the computed total to two decimals and sets `total` to `110.0`. `Invoice.issue(subtotal=100.0, total=50.0)` keeps `50.0`. The `is None` check keeps a given `0.0` as well, where a truthiness check would replace it. The computed value reaches the constructor as an ordinary argument, so field validation and invariants check it. The constructor computes nothing: `Invoice(subtotal=100.0)` leaves `total` empty. Entities, value objects and projections use the same factory form.

## Associations

Protean provides multiple options for linking an Aggregate to the Entities it encloses. Associations define relationships between the aggregate and its child entities, establishing clear parent-child hierarchies within aggregate boundaries.

For comprehensive documentation on relationships, see [Expressing Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md).

### One child entity

A field annotated with a child entity links the aggregate to one child. In the example below, `stats: "Statistic | None" = None` lets a `Post` hold at most one `Statistic`.

```
from datetime import UTC, datetime

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import field

publishing = Domain()


def utc_now():
    return datetime.now(UTC)


class Post(Aggregate):
    title: str | None = field(max_length=50, default=None)
    created_at: datetime = field(default_factory=utc_now)

    stats: "Statistic | None" = None
    comments: list["Comment"] = field(default_factory=list)


class Statistic(Entity, part_of=Post):
    likes: int | None = None
    dislikes: int | None = None


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
    added_at: datetime | None = None
```

```
In [1]: post = Post(title='Foo')

In [2]: post.stats = Statistic(likes=10, dislikes=1)

In [3]: current_domain.repository_for(Post).add(post)
```

### A list of child entities

A field annotated with a list of a child entity links the aggregate to many children. `default_factory=list` lets a `Post` start with no comments:

```
from datetime import UTC, datetime

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.fields import field

publishing = Domain()


def utc_now():
    return datetime.now(UTC)


class Post(Aggregate):
    title: str | None = field(max_length=50, default=None)
    created_at: datetime = field(default_factory=utc_now)

    stats: "Statistic | None" = None
    comments: list["Comment"] = field(default_factory=list)


class Statistic(Entity, part_of=Post):
    likes: int | None = None
    dislikes: int | None = None


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)
    added_at: datetime | None = None
```

Below is an example of adding multiple comments to the domain defined above:

```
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

```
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

| Exception             | When it occurs                                                                                                                                                                                                                                                                                                                                                                                                                        |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ValidationError`     | Field validation fails during construction or mutation (e.g. missing required field, value exceeds `max_length`). Contains a `messages` dict mapping field names to error lists.                                                                                                                                                                                                                                                      |
| `ValidationError`     | An `@invariant.post` or `@invariant.pre` check raises a validation error.                                                                                                                                                                                                                                                                                                                                                             |
| `NotSupportedError`   | Trying to instantiate an abstract aggregate directly.                                                                                                                                                                                                                                                                                                                                                                                 |
| `ConfigurationError`  | Raising an event that is not associated with this aggregate (`part_of` mismatch).                                                                                                                                                                                                                                                                                                                                                     |
| `IncorrectUsageError` | Event-sourced aggregate raises or replays an event with no matching `@apply` handler.                                                                                                                                                                                                                                                                                                                                                 |
| `IncorrectUsageError` | Event-sourced aggregate, or one of its entities, declares `unique=True` on a field other than the identifier.                                                                                                                                                                                                                                                                                                                         |
| `IncorrectUsageError` | Event-sourced aggregate, or one of its entities, declares `Index(..., unique=True)`. Raised at `domain.init()`.                                                                                                                                                                                                                                                                                                                       |
| `IncorrectUsageError` | A concrete aggregate, or one of its entities, declares `unique=True` on a field that can hold a dict, or names one as a key in `Index(..., unique=True)`. Raised at `domain.init()`. See [`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique).                                                                                                                                                               |
| `IncorrectUsageError` | A concrete aggregate, or one of its entities, declares `unique=True` on a value object field, and a field of the value object that is not `@computed` accepts `None`, holds another value object, a dict, a list or a set, or is annotated `str` with no `max_length` or with a class whose `serializer` returns `str`. Raised at `domain.init()`. See [`unique`](https://docs.proteanhq.com/dev/reference/fields/arguments/#unique). |

______________________________________________________________________

See also

**Concept overview:** [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md): What aggregates are, their core properties, and why they matter.

**Decision guidance:** [Choosing Element Types](https://docs.proteanhq.com/dev/concepts/building-blocks/choosing-element-types/index.md): When to use an aggregate vs. an entity vs. a value object.

**Related guides:**

- [Expressing Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md): Full relationship and association documentation.
- [Invariants](https://docs.proteanhq.com/dev/guides/domain-behavior/invariants/index.md): Enforcing business rules and state guards.
- [Raising Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/index.md): Publishing domain events from aggregates.
- [Repositories](https://docs.proteanhq.com/dev/guides/change-state/repositories/index.md): Persisting and retrieving aggregates.

**Patterns:**

- [Design Small Aggregates](https://docs.proteanhq.com/dev/patterns/design-small-aggregates/index.md): Why smaller aggregates lead to better systems.
- [Encapsulate State Changes](https://docs.proteanhq.com/dev/patterns/encapsulate-state-changes/index.md): Protecting aggregate internals with controlled mutation.
- [Factory Methods for Aggregate Creation](https://docs.proteanhq.com/dev/patterns/factory-methods-for-aggregate-creation/index.md): Encapsulating complex construction logic.
- [Model Aggregate Lifecycle as a State Machine](https://docs.proteanhq.com/dev/patterns/aggregate-state-machines/index.md): Explicit states and guarded transitions.
- [One Aggregate Per Transaction](https://docs.proteanhq.com/dev/patterns/one-aggregate-per-transaction/index.md): Keeping transaction boundaries clean.
