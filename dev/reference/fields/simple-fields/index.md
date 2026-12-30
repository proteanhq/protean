# Simple Fields

Applies to: DDD · CQRS · Event Sourcing

## String

A string field, for small- to large-sized strings. For large amounts of text, use [Text](#text).

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(min_length=2, max_length=50, sanitize=True)
```

**Optional Arguments**

- **`max_length`**: The maximum length (in characters) of the field. Defaults to 255.
- **`min_length`**: The minimum length (in characters) of the field. Defaults to `None` (no minimum).
- **`sanitize`**: Opt in to HTML sanitization (`bleach.clean()`) of the stored value. Default is `False`: the stored value is the raw input.

Sanitization is opt-in, and off by default

Sanitization belongs at the display layer. Escaping on write stores the value in one encoding (HTML), and that encoding corrupts the value in any other context that renders it (a plain-text email, a JSON API, a CSV export). The real control is encoding output where it is rendered. So `sanitize` is `False` by default, and you should pass `sanitize=True` only for a value that is rendered as HTML without output encoding. To set the default for a whole domain, use the [`[field_defaults] sanitize`](https://docs.proteanhq.com/dev/reference/configuration/#field_defaults) config key. Precedence is field kwarg > domain default > framework default.

Length bounds apply to the sanitized value

When `sanitize=True`, sanitization changes the length of a value: HTML-escaping grows it (`&` → `&amp;`) and stripping HTML comments/attributes shrinks it. So `min_length`/`max_length` are checked against **both** the raw input and the **stored** (sanitized) form. Because the stored form is bounded, a value that is accepted always round-trips through serialization and event-sourced replay. If *either* form is out of bounds, the input is rejected on write. So a raw length that looks fine can still be rejected once sanitized, and vice versa. If you need the raw form, widen the bound or pass `sanitize=False`. Pass it explicitly rather than leaving `sanitize` unset: an unset field follows the domain's `[field_defaults] sanitize` default, which a domain can set to `true`. A `choices` field is **never** sanitized, even with `sanitize=True`: its value must match a declared choice exactly. See [ADR-0026](https://docs.proteanhq.com/dev/adr/0026-max-length-bounds-the-sanitized-value/index.md).

## Text

A text field for large amounts of text. Text fields do not have size constraints.

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Book(Aggregate):
    title: str | None = field(max_length=255, default=None)
    content: str
```

**Optional Arguments**

- **`sanitize`**: Opt in to HTML sanitization (`bleach.clean()`) of the stored value. Default is `False`; see [String](#string) for when to opt in and the precedence rules.

## Integer

An integer. The field accepts an `int`, or a float or string that holds a whole number, such as `3.0` or `"3"`. It rejects a value with a fractional part, and rejects `True` and `False`, with a `ValidationError`.

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str | None = field(max_length=255, default=None)
    age: int
```

**Optional Arguments**

- **`max_value`**: The maximum numeric value of the field.
- **`min_value`**: The minimum numeric value of the field.

Each bound must be a finite number. The field raises `ValidationError` when you declare it with a NaN or infinite bound, a fractional bound too large for a float, or an integer bound with more digits than Python writes as text (4300 by default). With `choices`, the field checks each bound against the type of the choice values, as the IR does.

## Float

A floating-point number represented in Python by a float instance. The field accepts a `float`, an `int` or a string that holds a number, and rejects `True` and `False` with a `ValidationError`.

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Account(Aggregate):
    name: str | None = field(max_length=255, default=None)
    balance: float = 0.0
```

**Optional Arguments**

- **`max_value`**: The maximum numeric value of the field.
- **`min_value`**: The minimum numeric value of the field.

Each bound must be a finite number. The field raises `ValidationError` when you declare it with a NaN or infinite bound, or an `int` bound with more digits than Python writes as text (4300 by default). A field without `choices` also raises it for a `decimal.Decimal` or numeric-string bound too large for a float. With `choices`, the field checks each bound against the type of the choice values, as the IR does.

## Decimal

An exact decimal number, represented in Python by a `decimal.Decimal` instance. Prefer this over `Float` for money and other values where binary floating-point rounding is unacceptable.

```
from protean.fields import field


class Product(Aggregate):
    price: decimal.Decimal | None = field(
        precision=19, scale=4, min_value=0, default=None
    )
```

Declare `precision` and `scale` together, or neither. A field that sets only one raises `IncorrectUsageError`, on every element and every database. The error comes as Python creates the class, or at `domain.init()` when the annotation holds a name that Python cannot resolve while it creates the class. The rule also covers an item of a list or a set and a value of a dict. Protean checks the combined declaration, so a [shared type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) can set `precision` and the field can add `scale`.

A union of several types, such as `Custom(Decimal | int)`, takes neither number, and neither does a collection. To limit each item of a collection, use a shared type that declares both as the item type.

On PostgreSQL, MySQL, MariaDB and SQL Server, the field maps to `NUMERIC(precision, scale)`. SQLite stores the exact value as [text that sorts by number](https://docs.proteanhq.com/dev/reference/adapters/database/sqlite/#decimals).

When a field sets neither, the result depends on the database:

- **PostgreSQL**: The column is `NUMERIC`, which keeps every digit.
- **SQLite**: The column is the same as with the two numbers.
- **MySQL, MariaDB and SQL Server**: Protean raises `IncorrectUsageError` for a field that has a column of its own. The error comes when Protean builds the table's model, because the database would round each value to a whole number. A [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) that declares the column's type avoids the error.

The field of a command or an event, and the items of a list, set or dict, need neither on any database. Nor does a field of a value object inside another value object, which is stored whole in one column.

Values are string-encoded in JSON and event payloads, so they never round-trip through a binary float and never lose precision.

**Optional Arguments**

- **`precision`**: Total number of digits. Maps to `NUMERIC` precision, except on SQLite, and to Pydantic `max_digits`. Needs `scale`.
- **`scale`**: Number of digits after the decimal point. Maps to `NUMERIC` scale, except on SQLite, and to Pydantic `decimal_places`. Needs `precision`.
- **`max_value`**: The maximum numeric value of the field.
- **`min_value`**: The minimum numeric value of the field.

Each bound must be a finite number. The field raises `ValidationError` when you declare it with a NaN or infinite bound, or an `int` bound with more digits than Python writes as text (4300 by default). With `choices`, the field checks each bound against the type of the choice values, as the IR does.

## Date

A date, represented in Python by a `datetime.date` instance.

```
from datetime import date, datetime

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Post(Aggregate):
    title: str | None = field(max_length=255, default=None)
    published_on: date = field(default_factory=lambda: datetime.today().date())
```

```
In [1]: p = Post(title="It")

In [2]: p.to_dict()
Out[2]:
{'title': 'It',
 'published_on': '2024-05-09',
 'id': '88a21815-7d9b-4138-9cac-5a06889d4318',
 '_version': -1}
```

Protean converts a valid date string into a date object and rejects a string that is not a real date.

```
In [1]: post = Post(title='Foo', published_on="2020-01-01")

In [2]: post.to_dict()
Out[2]:
{'title': 'Foo',
 'published_on': '2020-01-01',
 'id': 'ffcb3b26-71f0-45d0-8ca0-b71a9603f792',
 '_version': -1}

In [3]: Post(title='Foo', published_on="2019-02-29")
...
ValidationError: {'published_on': ['Input should be a valid date or datetime, day value is outside expected range']}
```

## DateTime

A date and time, represented in Python by a `datetime.datetime` instance.

A field that you declare on an element class, or with `field()` on a plain mixin, holds every value as a UTC-aware `datetime`. It reads a naive value, or a naive string, as UTC and converts an aware value to UTC. It converts its `choices` the same way when it is declared. It reads the values of an `Enum` class of choices the same way when it builds its type. Each item of a `List(content_type=DateTime())`, `list[datetime]` or `set[datetime]` field and each value of a `dict[str, datetime]` field, declared in one of these two places, follow the same rule.

A field that the element takes from a Pydantic model that is not a Protean element skips the rule and keeps each `datetime` as given. So does a field that a plain mixin annotates without `field()`. To apply the rule, declare the field on the element class.

A plain value over a field inherited from another Protean element, such as `at = datetime(2026, 1, 1)`, replaces only the default. The field keeps the rule. The value can come from the class body or from a plain mixin.

A `Status` field whose Enum has `datetime` values keeps each value as the Enum declares it. So does a `List()` field whose `content_type` is a `Literal` of `datetime` values with `| None`.

A fact event class and a value object class from `value_object_from_entity()` copy the fields of an aggregate or entity. The copy of a declared field follows the rule of that field. One copy differs. When a Pydantic model types a field with a [shared field type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types), the field skips the rule and its copy follows it. The copy of a [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) field follows the rule of a field declared with the method's return type.

Compare a field that follows the rule with an aware value, such as `datetime.now(UTC)`: Python raises `TypeError` when `<` compares a naive `datetime` with an aware one.

```
from datetime import UTC, datetime

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Post(Aggregate):
    title: str | None = field(max_length=255, default=None)
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
```

```
In [1]: p = Post(title="It")

In [2]: p.to_dict()
Out[2]:
{'title': 'It',
 'created_at': '2024-05-09T17:12:11.373300+00:00',
 'id': '3a96e434-06ab-4244-80a8-76edbd621a27',
 '_version': -1}
```

### Auto-populated timestamps

`DateTime` and `Date` support two Django-parity flags that let the persistence layer stamp the field on save:

- **`auto_now_add=True`**: Set to the current UTC time on the **create** save, then never touched again. Use it for `created_at`.
- **`auto_now=True`**: Set to the current UTC time on **every** save (create and update). Use it for `updated_at`.

The annotated form states the same two roles with [`timestamp()`](#timestamp):

```
import datetime

from protean.fields import field, timestamp


class Article(Aggregate):
    title: str | None = field(max_length=100, default=None)
    created_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")
```

Outside event sourcing, the constructor fills both `timestamp()` fields, and the values are equal until the first save.

The two flags are mutually exclusive, are only valid on `DateTime`/`Date` fields, and cannot be combined with `required=True` (the value is filled at save time, so the field must be optional). Unlike a construction-time `default=utc_now`, an `auto_now*` field is `None` until the first save. Protean stamps the value on the `repository.add()` → save path. Pass `apply_hooks=False` to the DAO's `save()` to skip the stamp.

[`protean upgrade`](https://docs.proteanhq.com/dev/reference/cli/upgrade/#identifiers-and-time-roles) rewrites both flags as `timestamp()`.

The deprecated `DAO.update()` and `QuerySet.update()` also stamp each aggregate they save, and take `apply_hooks=False`. Both emit `RemovedInProtean020Warning` (see the [deprecation warning](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/#update)). In their place, load the aggregate, call a behaviour method, and save it with `repository.add()`.

The stamp does not run the aggregate's `@invariant.pre` checks. So you can still save an aggregate after `close()`, even when its pre-invariant rejects changes to a closed aggregate. The `@invariant.post` checks run once after the stamp. If one fails, the save is aborted with a `ValidationError` whose `location` names the stamping and the fields, for example `auto_now stamping of updated_at on Account`.

See [Track Audit and Lifecycle Fields](https://docs.proteanhq.com/dev/patterns/track-audit-fields/index.md) for the full recipe (abstract base + timestamps + `created_by`/`updated_by`).

## timestamp

`timestamp(on=...)` declares a `datetime.datetime` field whose value Protean sets from the domain clock (`domain.clock`). The value is an aware UTC `datetime`. A value object built outside a domain context takes the time from the system clock.

```
class Order(Aggregate):
    customer: str | None = field(max_length=50, default=None)
    placed_at: datetime.datetime = timestamp(on="create")
    updated_at: datetime.datetime = timestamp(on="save")
```

- **`on="create"`**: Protean sets the value when it builds the object.
- **`on="save"`**: Protean sets the value when it builds the object, and again before each save.

**Fill and refresh**

These rules hold outside event sourcing. An event-sourced aggregate follows the rules under **Event-sourced aggregates** below.

- The constructor fills each `timestamp()` field the caller passes no value for. All the fields of one object take one clock reading, so a new `Order` holds equal `placed_at` and `updated_at` values.
- Before `domain.init()`, the constructor of an entity with a string `part_of` raises `IncorrectUsageError`. The list under **Event-sourced aggregates** gives the full rule.
- The constructor keeps a value the caller passes. A passed `None` raises `ValidationError` on the field.
- A value object compares by its field values. Two value objects built from the same data at different clock times are unequal.
- A repository load keeps the stored values.
- A command or an event that Protean rebuilds from a stored message keeps the stored payload. When the payload holds no value for the field, the field stays unset.
- Before each save of an aggregate, an entity or a projection, Protean sets each `on="save"` field to the clock time. A value you assigned before the save is replaced. Protean never changes an `on="create"` field on save.
- Aggregate enrichers run after the refresh, so an enricher can set an `on="save"` field.
- When an `@invariant.post` check fails after the refresh, the `ValidationError` names the refresh in its `location`, for example `timestamp refresh of updated_at on Order`. When the class also has `auto_now` fields, the `location` names both steps, as in `auto_now stamping of changed_at and timestamp refresh of updated_at on Order`.
- `apply_hooks=False` on the DAO's `save()` skips the refresh. The deprecated `DAO.update()` and `QuerySet.update()` also take it (see the [deprecation warning](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/#update)). In their place, load the aggregate, call a behaviour method, and save it with `repository.add()`.
- `Cache.add` sets each `on="save"` field of the projection before it caches the data, so the object and the cached data hold the same time.
- A process manager fills both roles when it starts. Each transition sets the `on="save"` fields again.

**Event-sourced aggregates**

On an event-sourced aggregate and its entities, the value comes from the applied event's `_metadata.headers.time`. A replay of the stored events sets the same values, whatever the clock reads at the replay.

- Before an `@apply` method runs, Protean sets the aggregate's `on="save"` fields to the event time. It sets an `on="create"` field only when the field has no value yet.
- A child that the method adds to a `HasMany` field or assigns to a `HasOne` field takes the event time in its unset `on="create"` fields and in its `on="save"` fields. The method can add the child with `add_<field>()`, a list call such as `append()`, or an assignment of the whole list. A child added below another child takes the event time too.
- When the method assigns a field of an existing child, the child's `on="save"` fields take the event time. Other children keep their time. A change to a child below the child moves the times of that lower child only.
- A child built with `from_value_object()` takes no time from the value object. The event that adds it sets its time.
- A value the method assigns to a time field wins over the event time.
- The constructor raises `TypeError` for a time field, with a value or with `None`. The rule holds for `init=False` fields and for children built inside an `@apply` method.
- An assignment to a time field outside an `@apply` method raises `IncorrectUsageError`, and the field keeps its value. A `frozen=True` field raises the same error.
- A read of a time field that holds no value raises `IncorrectUsageError`. The field holds no value before the first event, and on a child that no `@apply` method added. `getattr()` with a default and `hasattr()` raise it too. `to_dict()`, `deepcopy`, `repr()` and `==` work on the unset field.
- Before `domain.init()`, building an entity with a `timestamp()` field raises `IncorrectUsageError` while its `part_of` chain names a class by string, as in `part_of="Journal"`. The rule covers the entities of a state-stored aggregate too. With `part_of=Journal`, the class, the entity raises `IncorrectUsageError` until `Journal` is registered. Once `Journal` is registered as event-sourced, the entity builds with its time fields unset.
- A fact event copies the time fields as the aggregate holds them at save.
- A snapshot load keeps the stored times. When a snapshot holds no value for a time field of the aggregate or a child, the repository discards the snapshot and replays the events.

**Arguments**

`timestamp()` requires `on`. It takes the other keywords of `field()`, except `default` and `default_factory`. The two keywords raise `TypeError` at the call, because the clock supplies the value.

`init=False` keeps the field out of the constructor's keywords. Protean still fills it. On an aggregate, an entity, a projection or a process manager, `frozen=True` is valid with `on="create"` and refuses each assignment after construction.

**Refused declarations**

- `on` holds a value other than `"create"` or `"save"`.
- `on="save"` with `frozen=True` or `identifier=True`.
- The annotation is not `datetime.datetime`. For a `datetime.date` field with `on="create"`, use `field(default_factory=...)` with a factory that reads the domain clock.
- The annotation accepts `None`, as in `datetime | None`.
- `on="save"` on a value object, a command, an event or a query. These elements never change after they are built, so they take `on="create"`.
- A shared type holds the `timestamp()` call, as in `type CreatedAt = Annotated[datetime, timestamp(on="create")]`. Declare `timestamp()` on each field.

## Time and timedelta

A field annotated `datetime.time` holds a time of day. A field annotated `datetime.timedelta` holds a duration, which can be negative. Neither has a field class of its own.

```
# fragment
from datetime import time, timedelta


class DeliverySlot(Aggregate):
    opens: time
    length: timedelta
```

Each database stores both types to the microsecond:

| Database          | `time` column                        | `timedelta` column                                |
| ----------------- | ------------------------------------ | ------------------------------------------------- |
| PostgreSQL        | `TIME WITHOUT TIME ZONE`             | `INTERVAL`                                        |
| SQLite            | `TIME`                               | `DATETIME`, holding the offset from 1970-01-01    |
| MySQL and MariaDB | `TIME(6)`                            | `DATETIME(6)`, holding the offset from 1970-01-01 |
| SQL Server        | `TIME`                               | `DATETIME2`, holding the offset from 1970-01-01   |
| Elasticsearch     | `keyword`, holding the ISO 8601 text | `long`, holding the whole number of microseconds  |

On SQLite, MySQL, MariaDB and SQL Server, 1970-01-01 plus the duration must fall in the years 1 to 9999. A save of a longer duration raises `TransactionError`, whose message names the `OverflowError`.

To convert a column that Protean 0.18 created, see the [0.19 migration guide](https://docs.proteanhq.com/dev/reference/migration/v0-19/#time-timedelta-and-set-fields-get-columns-of-their-own-type).

A filter compares the values as times and durations on every database. So `length__gt=timedelta(hours=1, minutes=30)` matches a ten-hour slot.

A `time` field that you declare on an element class, or with `field()` on a plain mixin, holds a time with no `tzinfo` or UTC offset. The field raises `ValidationError` for an aware `time`, for text with an offset, such as `"09:00:00Z"`, and for a number. The rule covers each `time` in a list, a set or a dict.

A plain value over a field inherited from another Protean element, such as `opens = time(1)`, replaces only the default. The field keeps these checks. The value can come from the class body or from a plain mixin.

When you declare such a field by its annotation, a default or a choice with a `tzinfo` raises `IncorrectUsageError`. The error comes as Python creates the class, or at `domain.init()` when the annotation holds a name that Python cannot resolve while it creates the class. On a field with a `before`, `wrap` or `plain` Pydantic validator, Protean skips this check of the default and validates the default when you build an instance with it.

A field that the element takes from a Pydantic model that is not a Protean element skips these checks. So does a field that a plain mixin annotates without `field()`. To apply the checks, declare the field on the element class.

A repository query that filters on a checked `time` field raises `ValidationError` for a `time` with a `tzinfo`. An `update_all()` that sets the field raises it for an aware `time`, text with an offset or a number. A query on a field that skips the checks accepts an aware `time`.

Keep the time zone in a second field:

```
# fragment
from datetime import time


class Shop(Aggregate):
    opens: time
    time_zone: str = field(max_length=64)


Shop(opens=time(9), time_zone="Europe/Paris")
```

## Boolean

A `True`/`False` field.

```
from protean import Aggregate, Domain

domain = Domain()


class User(Aggregate):
    name: str
    subscribed: bool = False
```

```
In [1]: u = User(name="John Doe")

In [2]: u.to_dict()
Out[2]:
{'name': 'John Doe',
 'subscribed': False,
 'id': '69190dd4-12a6-4666-a799-9409ddab39cd',
 '_version': -1}
```

## Auto

### auto()

`auto()` declares an identifier or a surrogate key whose value comes from the domain's identity settings. The annotation states the field's type and accepts no `None` value.

```
# fragment
from protean import Aggregate
from protean.fields import auto


class Customer(Aggregate):
    customer_id: str = auto(identifier=True)
    account_key: str = auto()
```

Protean generates a value when the caller omits it. Pydantic validates generated and caller-supplied values against the annotation. A `str` field therefore refuses an integer, while a `uuid.UUID` field parses UUID text into a `UUID`.

`auto()` accepts the options of `field()`, apart from `default` and `default_factory`. Use `field(default_factory=...)` for a custom default. `auto()` takes no per-field identity settings.

An off-identifier `auto()` field adds no uniqueness. Pass `unique=True` when the surrogate key must be unique, with a `max_length` when the field is a `str`. Value objects reject `auto()` because they have no identity of their own.

On a concrete element, `Domain.init()` checks the annotation against the domain's `identity_type`. A `string` domain takes `str`, an `integer` domain takes `int`, and a `uuid` domain takes `uuid.UUID` or `str`. On an abstract element, `Domain.init()` accepts `str`, `int` and `uuid.UUID` under every `identity_type`.

### Auto

Automatically-generated unique identifiers.

When the caller passes no value, Protean generates one for an `Auto` field and for an `Identifier(identifier=True)` field. A field with a `default` or a `default_factory` takes its default instead. A plain `Identifier()` with no default holds `None`. `Identifier` takes no `identity_*` options. `Auto` sets `required=False`, so Protean ignores `required=True` on an `Auto` field.

`Auto` takes keyword arguments only. Declare a sequence number as `field(default_factory=..., unique=True)`, as [Add a sequence number](https://docs.proteanhq.com/dev/guides/domain-definition/identity/#add-a-sequence-number) shows. Leave out `unique=True` on an event-sourced aggregate, its entities and a value object, which refuse it.

**Optional Arguments**

- **`identity_strategy`**: The strategy that generates the identity value. If not provided, the strategy defined at the domain level is used.
- **`identity_function`**: A function that is used to generate the identity value. If not provided, the function defined at the domain level is used.
- **`identity_type`**: The type of the identity value. If not provided, the type defined at the domain level is used. On a SQL provider, an `Auto` field with `identifier=True` gets a column of this type. A column that links to the field gets the same type.

The identity params are useful when constructing an entity whose identity schema differs from the default.

An aggregate, an entity or a projection that declares no identifier gets a field named `id` that holds its unique identifier.

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(min_length=2, max_length=50, sanitize=True)
```

```
In [1]: list(declared_fields(Person))
Out[1]: ['name', 'id']

In [2]: p = Person(name='John Doe')

In [3]: p.to_dict()
Out[3]:
{'name': 'John Doe',
 'id': '7d32e929-e5c5-4856-a6e7-1ebf12e6259e',
 '_version': -1}
```

Identity values are UUIDs by default. You can customize this behavior with `identity_strategy` and `identity_type` [config attributes](https://docs.proteanhq.com/dev/reference/configuration/#identity_strategy).

The [Identity](https://docs.proteanhq.com/dev/reference/domain-elements/identity/index.md) section covers identities in Protean.

[`protean upgrade`](https://docs.proteanhq.com/dev/reference/cli/upgrade/#identifiers-and-time-roles) rewrites `Auto` as `auto()` or `field()`.

## Identifier

An Identifier. It always holds its value as a string. The `identity_type` configuration attribute does not change that, and `Identifier` takes no `identity_type` argument. On a SQL provider the column type does follow the domain's `identity_type`, so on an `integer` domain the string is stored in an integer column. An `Identifier` with no default then gets a 128-bit integer under the `uuid` strategy, which `Domain.init()` refuses (see [`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type)).

An identifier declared by annotation holds a value of its annotated type. Here `user_id` is an `int`:

```
from protean import Aggregate, Domain
from protean.fields import auto
from protean.utils import IdentityType

domain = Domain()

# Customize the identity type
domain.config["identity_type"] = IdentityType.INTEGER.value


class User(Aggregate):
    user_id: int = auto(identifier=True)
    name: str
    subscribed: bool = False
```

```
In [1]: user = User(user_id=1, name="John Doe")

In [2]: user.to_dict()
Out[2]: {'user_id': 1, 'name': 'John Doe', 'subscribed': False, '_version': -1}
```

Refer to [Identity](https://docs.proteanhq.com/dev/reference/domain-elements/identity/index.md) section for more on identities in Protean.

[`protean upgrade`](https://docs.proteanhq.com/dev/reference/cli/upgrade/#identifiers-and-time-roles) rewrites `Identifier` as an annotation, with `auto()` or `field()` where needed.

## Status

A status field for modeling aggregate lifecycle states with enforced transitions. `Status(OrderStatus)` requires an Enum class as the first argument. Its valid values are the Enum members' `value` attributes. The annotated form names the Enum and holds its members:

```
from enum import Enum


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class Order(Aggregate):
    status: OrderStatus = OrderStatus.DRAFT
```

Without `transitions`, `Status` accepts only the values of its Enum and enforces no transition rules. The values may be of any type, so an Enum with integer values builds a `Status` field. The same Enum raises `IncorrectUsageError` as the choices of a `String` field. See [`choices`](https://docs.proteanhq.com/dev/reference/fields/arguments/#choices).

### Enforcing transitions

Pass a `transitions` dict mapping each state to its allowed next states:

```
class Order(Aggregate):
    status: OrderStatus = field(
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
            OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
            # DELIVERED and CANCELLED are terminal: absent from keys
        },
        default=OrderStatus.DRAFT,
    )
```

A state that does not appear as a key in the transitions dict is a **terminal state**. The field allows no outgoing transitions from a terminal state. An empty map, `transitions={}`, makes every state terminal.

Same-value assignments are also validated against the map. To make a state **idempotent** (self-transition allowed), include it in its own target list:

```
# fragment
OrderStatus.CANCELLED: [OrderStatus.CANCELLED],  # cancel() is idempotent
```

```
In [1]: order = Order()

In [2]: order.status = "PLACED"  # DRAFT → PLACED: allowed

In [3]: order.status = "SHIPPED"
ValidationError: {'status': ["Invalid status transition from 'PLACED' to 'SHIPPED'. Allowed transitions: CONFIRMED, CANCELLED"]}
```

### Programmatic checking

Use `can_transition_to()` to check whether a transition is valid without raising `ValidationError`:

```
# fragment
with domain.domain_context():
    order = Order()
    order.status = "PLACED"

order.can_transition_to("status", OrderStatus.SHIPPED)  # False
order.can_transition_to("status", OrderStatus.CONFIRMED)  # True
```

The method raises `IncorrectUsageError` when the field name is not a field of the class.

**Optional Arguments**

- **`transitions`**: A dict mapping each status to a list of allowed target statuses. When provided, the framework prevents illegal transitions. Accepts both Enum members and member values as keys/values. A member of another Enum, or a value that is not a member value, raises `IncorrectUsageError` when the class is created. A state must list itself as a target to allow idempotent self-transitions.

### `transitions` on `field()`

An annotated field takes the same map through `field()`. The field then holds Enum members:

```
from enum import Enum

from protean.fields import field


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"
    CONFIRMED = "CONFIRMED"
    SHIPPED = "SHIPPED"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class Order(Aggregate):
    status: OrderStatus = field(
        default=OrderStatus.DRAFT,
        transitions={
            OrderStatus.DRAFT: [OrderStatus.PLACED, OrderStatus.CANCELLED],
            OrderStatus.PLACED: [OrderStatus.CONFIRMED, OrderStatus.CANCELLED],
            OrderStatus.CONFIRMED: [OrderStatus.SHIPPED],
            OrderStatus.SHIPPED: [OrderStatus.DELIVERED],
        },
    )
```

Protean checks the declaration when it creates the class:

- The annotation must be an Enum class, alone or with `| None`. Any other annotation raises `IncorrectUsageError`.
- Every key and every target must be a member of the annotated Enum. A string or a member of another Enum raises `IncorrectUsageError`.

A type checker reads `field()` as returning the Enum of the map. mypy and pyright report a map whose states do not match the annotation.

The map behaves as it does on `Status`. A state absent from the map's keys is terminal, and `transitions={}` makes every state terminal.

### Elements that refuse a transition map

Commands, events, queries and value objects never change after they are built. A transition map on one of their fields, through `Status` or `field()`, raises `IncorrectUsageError` when the class is created.

Projections and process managers enforce the map on each assignment after they are built. A repository load, and a process manager rebuilt from its transition events, restore the stored state without the check.

Refer to the [Status Transitions](https://docs.proteanhq.com/dev/guides/domain-behavior/status-transitions/index.md) guide for detailed usage patterns including `atomic_change` and event-sourced aggregates.

## JSON forms

`to_dict()` writes each type in one JSON form. The form is the same for a field value, a list item, a set item, a dict value and a value object's field. Event and command payloads carry the same forms. A SQL database stores each value of a `dict[str, T]` field in the same form.

On an element that keeps the [default model configuration](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#pydantic-validators-and-settings), the constructor reads the JSON form of each type in the table below. When each value object and entity that `Order` holds also keeps that configuration, `Order.from_dict(order.to_dict(), rebuild=True)` rebuilds equal field values, with the exceptions listed below.

Three kinds of field follow their own declaration, on the element and on each value object and entity that it holds:

- **A [`Custom()`](https://docs.proteanhq.com/dev/reference/fields/custom-fields/index.md) field:** it reads what its type or converter accepts.
- **A field that the element takes from a Pydantic model that is not a Protean element:** it reads what that model's field accepts.
- **A field with a Pydantic `@field_validator` or `@validator`:** the validator runs again on a rebuild, and it can refuse or change the value.

A field does not read back an equal value from the JSON form of these values:

- **A `time` or a `datetime` with a UTC offset in seconds, such as `+00:00:30`:** a field that skips the [`time` checks](#time-and-timedelta) or the [`datetime` rule](#datetime) can hold it.
- **A [`Status`](#status) value that is no `str`, `int`, `float` or `bool`:** an Enum whose values are dates gives such a field. A `List()` of `Status` items over UTC-aware `datetime` values reads the text.
- **An infinite `Decimal` in a field with `choices`:** the field refuses the text of its own choice.
- **An item of an untyped [`List()`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#list) that JSON has no type for, such as a `date`:** the field keeps the JSON form of the item, so a `date` comes back as text.
- **A `bytes` value in a field that skips the base64 rule:** see [Base64 text for `bytes`](#base64-text-for-bytes).

A field with `choices` can also refuse [a large `int` choice](https://docs.proteanhq.com/dev/reference/fields/arguments/#choices).

| Python type                   | JSON form                                                                       | Example                                  |
| ----------------------------- | ------------------------------------------------------------------------------- | ---------------------------------------- |
| `str`, `int`, `float`, `bool` | The value itself                                                                | `42`                                     |
| `decimal.Decimal`             | Its text                                                                        | `"10.50"`                                |
| `datetime.date`               | ISO 8601 date                                                                   | `"2024-05-09"`                           |
| `datetime.datetime`           | ISO 8601 date and time, with the UTC offset when the value has one              | `"2024-05-09T17:12:11.373300+00:00"`     |
| `datetime.time`               | ISO 8601 time, with the microseconds and the UTC offset when the value has them | `"10:30:00"`, `"10:30:00.000500"`        |
| `datetime.timedelta`          | ISO 8601 duration in days, hours, minutes and seconds                           | `"P1DT2H3M4.5S"`                         |
| `uuid.UUID`                   | RFC 4122 text, lowercase with hyphens                                           | `"12345678-1234-5678-1234-567812345678"` |
| `bytes`                       | Standard base64 with padding (RFC 4648, section 4)                              | `"AP9oaQ=="`                             |
| An Enum                       | The member's value                                                              | `"HIGH"`                                 |

### Duration form

A `timedelta` writes as `[-]P[<d>D][T[<h>H][<m>M][<s>[.<f>]S]]`. A negative duration writes a minus sign before `P`, then the parts of its absolute value. Protean leaves out each zero part, and a zero duration writes `PT0S`. The seconds fraction keeps up to six digits, with trailing zeros removed. Protean never writes years, months or weeks, because a month and a year have no fixed length.

| `timedelta`                                          | JSON form        |
| ---------------------------------------------------- | ---------------- |
| `timedelta(hours=2)`                                 | `"PT2H"`         |
| `timedelta(days=1, hours=2, minutes=3, seconds=4.5)` | `"P1DT2H3M4.5S"` |
| `timedelta(days=-1, seconds=3600)`                   | `"-PT23H"`       |
| `timedelta(0)`                                       | `"PT0S"`         |
| `timedelta(microseconds=1)`                          | `"PT0.000001S"`  |

### Base64 text for `bytes`

A `bytes` field reads a `str` as strict standard base64. A `bytes` item of a `list` or a `set`, and a `bytes` value of a `dict`, read the same way. A `bytes` value stays as it is.

```
# fragment
class Attachment(Aggregate):
    content: bytes


Attachment(content="AP9oaQ==").content  # b"\x00\xffhi"
Attachment(content="AP9o*Q==")
# ValidationError: {'content': ["Base64 decoding error: 'Only base64 data is allowed'"]}
```

The error text after `Base64 decoding error:` is the reason Python's `base64.b64decode()` gives for the text.

These fields skip the base64 rule:

- A field that a plain mixin annotates without `field()`.
- A field that the element takes from a Pydantic model that is not a Protean element.
- A field declared without `field()` whose annotation holds a name that Python cannot resolve while it creates the class, such as an alias of `bytes` defined later in the module.

When the element keeps the [default model configuration](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#pydantic-validators-and-settings) and the field has no constraint or validator, such a field encodes the text as UTF-8. It holds `b"AP9oaQ=="` for the text `"AP9oaQ=="`. To apply the rule, declare the field on the element class with `field()`.

### Column type of a `bytes` field

A SQL database stores a `bytes` field in a binary column:

| Database          | Column           |
| ----------------- | ---------------- |
| PostgreSQL        | `BYTEA`          |
| SQLite            | `BLOB`           |
| MySQL and MariaDB | `LONGBLOB`       |
| SQL Server        | `VARBINARY(max)` |

A `list`, `set` or `dict` stores its `bytes` items as base64 text. A [`Custom(bytes)`](https://docs.proteanhq.com/dev/reference/fields/custom-fields/index.md) field stores base64 text in a string column.

MySQL, MariaDB and SQL Server cannot index the whole binary column. Protean raises `IncorrectUsageError` for a `bytes` field with `unique=True` when it builds the model for one of these databases. The check skips a field when a [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) declares the type of its column. Declare a sized type, such as `VARBINARY(64)`. An `Index` over a `bytes` field raises the same error, unless the model declares a sized column for the field. PostgreSQL and SQLite accept a unique `bytes` field and an `Index` over one.
