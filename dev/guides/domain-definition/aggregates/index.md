# Aggregates

DDD CQRS ES

Here is how to declare an aggregate, give it fields and child entities, and choose how Protean stores it. To learn what an aggregate is and why every change goes through its root, see [Aggregates](https://docs.proteanhq.com/dev/concepts/building-blocks/aggregates/index.md).

## Declare an aggregate

Subclass `Aggregate`:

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

## Add fields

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

## Create an aggregate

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
    post = Post(name="My First Post", created_on=datetime.date(2024, 1, 1))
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

Protean adds the `id` attribute. [Identity](https://docs.proteanhq.com/dev/guides/domain-definition/identity/index.md) shows how to declare an identifier of your own.

______________________________________________________________________

Advanced

The following section covers event-sourced aggregate initialization, relevant when using the [Event Sourcing](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md) pathway.

### Create an event-sourced aggregate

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

## Share fields through a base class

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

## Store the aggregate in another database

Name an entry of `[databases]` with the `database` keyword:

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

An aggregate with no `database` keyword goes to the `default` database, which every configuration needs. See [Configuration](https://docs.proteanhq.com/dev/reference/configuration/#databases).

## Name the stream category

Set the [stream category](https://docs.proteanhq.com/dev/concepts/async-processing/stream-categories/index.md) of the aggregate's events and commands with `stream_category`:

```
from protean import Aggregate, Domain

domain = Domain(name="Ordering")


class Order(Aggregate, stream_category="customer_orders"): ...


# Internally becomes: "ordering::customer_orders"
```

## Raise fact events

Set `fact_events=True` to raise an event that carries the full state of the aggregate when a repository saves a change:

```
class Customer(Aggregate, fact_events=True):
    name: str | None = field(max_length=100, default=None)
    email: str | None = field(max_length=255, default=None)
```

[Fact Events](https://docs.proteanhq.com/dev/guides/domain-behavior/raising-events/#fact-events) lists the changes that raise one and names the stream it goes to. The [Fact Events as Integration Contracts](https://docs.proteanhq.com/dev/patterns/fact-events-as-integration-contracts/index.md) pattern covers when to use them.

## Change the query limit

Set the number of records that a query returns by default with `limit`. `None` removes the limit:

```
class Product(Aggregate, limit=500): ...


class AuditLog(Aggregate, limit=None): ...
```

## Declare indexes

Pass a list of [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) objects, one per query path beyond primary-key lookup, such as a uniqueness invariant, a composite filter and sort, or a correlation lookup:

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

[Declaring Indexes](https://docs.proteanhq.com/dev/guides/domain-definition/indexes/index.md) gives the steps for each kind of index, and [Index Aggregates for Query Paths](https://docs.proteanhq.com/dev/patterns/index-aggregates-for-query-paths/index.md) covers what to index.

## Store the aggregate as events

Set `event_sourced=True`. Change state with `raise_()` and `@apply` handlers, and never assign a field in a business method. The [Event Sourcing pathway](https://docs.proteanhq.com/dev/guides/pathways/event-sourcing/index.md) walks through a complete aggregate. [Evolution-aware classification](https://docs.proteanhq.com/dev/reference/compatibility/#evolution-aware-classification) states how to remove a field from an event-sourced aggregate with the `reserved` keyword.

## Compute a default from other fields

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

## Link child entities

Name the child entity in a field's annotation. [Expressing Relationships](https://docs.proteanhq.com/dev/guides/domain-definition/relationships/index.md) gives the steps for changing, moving and limiting the children.

### Hold one child entity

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

### Hold a list of child entities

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

### Navigate between parent and child

Protean adds two fields to each child entity, the parent object and the parent's identity. It names them after the class whose field holds the child, such as `post` and `post_id`. You can navigate in both directions:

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

## Common errors

The [errors table](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#aggregate-errors) lists the common exceptions from declaring, building or changing an aggregate. [Errors at class creation](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#errors-at-class-creation) lists the errors that an invalid declaration raises.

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
