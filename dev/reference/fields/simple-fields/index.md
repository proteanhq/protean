# Simple Fields

Applies to: DDD · CQRS · Event Sourcing

## `str`

A `str` field holds text. For large amounts of text, leave out `max_length`, as [Long text](#text) shows.

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str = field(min_length=2, max_length=50, sanitize=True)
```

**Optional Arguments**

- **`max_length`**: The maximum length (in characters) of the field. Defaults to `None` (no maximum).
- **`min_length`**: The minimum length (in characters) of the field. Defaults to 1 on a `str` field and to `None` (no minimum) on a `str | None` field.
- **`sanitize`**: Opt in to HTML sanitization (`bleach.clean()`) of the stored value. Default is `False`: the stored value is the raw input.

Sanitization is opt-in, and off by default

Sanitization belongs at the display layer. Escaping on write stores the value in one encoding (HTML), and that encoding corrupts the value in any other context that renders it (a plain-text email, a JSON API, a CSV export). The real control is encoding output where it is rendered. So `sanitize` is `False` by default, and you should pass `sanitize=True` only for a value that is rendered as HTML without output encoding. To set the default for a whole domain, use the [`[field_defaults] sanitize`](https://docs.proteanhq.com/dev/reference/configuration/#field_defaults) config key. Precedence is field kwarg > domain default > framework default.

Length bounds apply to the sanitized value

When `sanitize=True`, sanitization changes the length of a value: HTML-escaping grows it (`&` → `&amp;`) and stripping HTML comments/attributes shrinks it. So `min_length`/`max_length` are checked against **both** the raw input and the **stored** (sanitized) form. Because the stored form is bounded, a value that is accepted always round-trips through serialization and event-sourced replay. If *either* form is out of bounds, the input is rejected on write. So a raw length that looks fine can still be rejected once sanitized, and vice versa. If you need the raw form, widen the bound or pass `sanitize=False`. Pass it explicitly rather than leaving `sanitize` unset: an unset field follows the domain's `[field_defaults] sanitize` default, which a domain can set to `true`. A `choices` field is **never** sanitized, even with `sanitize=True`: its value must match a declared choice exactly. See [ADR-0026](https://docs.proteanhq.com/dev/adr/0026-max-length-bounds-the-sanitized-value/index.md).

## Long text

A `str` field with no `max_length` accepts text of any length. Here `content` holds the text of a book:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Book(Aggregate):
    title: str | None = field(max_length=255, default=None)
    content: str
```

**Optional Arguments**

- **`sanitize`**: Opt in to HTML sanitization (`bleach.clean()`) of the stored value. Default is `False`; see [`str`](#string) for when to opt in and the precedence rules.

## `int`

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

Write each bound as an `int`. The field raises `ValidationError` when you declare it with a NaN or infinite bound, or a bound with more digits than Python writes as text (4300 by default).

## `float`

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

Each bound must be a finite number. The field raises `ValidationError` when you declare it with a NaN or infinite bound, or an `int` bound with more digits than Python writes as text (4300 by default). It also raises `ValidationError` for a `decimal.Decimal` bound too large for a float.

## `decimal.Decimal`

An exact decimal number, represented in Python by a `decimal.Decimal` instance. Prefer this over `float` for money and other values where binary floating-point rounding is unacceptable.

```
from protean.fields import field


class Product(Aggregate):
    price: decimal.Decimal | None = field(
        precision=19, scale=4, min_value=0, default=None
    )
```

Declare `precision` and `scale` together, or neither. A field that sets only one raises `IncorrectUsageError`, on every element and every database. The error comes as Python creates the class, or at `domain.init()` when the annotation holds a name that Python cannot resolve while it creates the class. The rule also covers an item of a list or a set and a value of a dict. Protean checks the combined declaration, so a [shared type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) can set `precision` and the field can add `scale`.

A collection takes neither number. To limit each item of a collection, use a shared type that declares both as the item type.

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

Protean checks `precision` and `scale` again when it loads a stored event. An event that holds more digits than its field allows raises `DeserializationError`.

Each bound must be a finite number. The field raises `ValidationError` when you declare it with a NaN or infinite bound, or an `int` bound with more digits than Python writes as text (4300 by default).

## `datetime.date`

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

## `datetime.datetime`

A date and time, represented in Python by a `datetime.datetime` instance.

A field that you declare on an element class, or with `field()` on a plain mixin, holds every value as a UTC-aware `datetime`. It reads a naive value, or a naive string, as UTC and converts an aware value to UTC. It converts its `choices` the same way when it is declared. Each item of a `list[datetime]` or `set[datetime]` field and each value of a `dict[str, datetime]` field, declared in one of these two places, follow the same rule. A `date` field does not follow the rule.

A field that the element takes from a Pydantic model that is not a Protean element skips the rule and keeps each `datetime` as given. So does a field that a plain mixin annotates without `field()`. To apply the rule, declare the field on the element class.

A plain value over a field inherited from another Protean element, such as `at = datetime(2026, 1, 1)`, replaces only the default. The field keeps the rule. The value can come from the class body or from a plain mixin.

A fact event class copies the fields of an aggregate, and it holds a value object for each child entity. The copy of a declared field follows the rule of that field. One copy differs. When a Pydantic model types a field with a [shared field type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types), the field skips the rule and its copy follows it. The copy of a [`@computed`](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#computed-fields) field follows the rule of a field declared with the method's return type. The copy of a value object field applies this to the `@computed` methods of its value object. The aggregate, entity or value object keeps each `datetime` that the method returns as given. To read the same value from both, return a UTC-aware `datetime`.

`update_all()` and `claim()` convert each `datetime` in a list, set or dict field that follows the rule to UTC before they store it. A filter on the field converts each `datetime` in its value the same way. Both parse text inside the collection, such as `["2026-01-01T09:00:00"]`, as the field does. `update_all()` stores text that does not parse in a `list[datetime]` field as given on the memory and SQLite adapters. The field itself refuses that text.

Compare a field that follows the rule with an aware value, such as `datetime.now(UTC)`: Python raises `TypeError` when `<` compares a naive `datetime` with an aware one. `==` between the two raises no error and returns `False`.

`default_factory=datetime.now` returns the host's local time, and the field reads it as UTC. Declare `default_factory=lambda: datetime.now(UTC)` instead.

The [IR](https://docs.proteanhq.com/dev/reference/ir-specification/#field-attributes) and the JSON Schema that [`protean schema`](https://docs.proteanhq.com/dev/reference/cli/schema/index.md) generates list each datetime choice in UTC, as `"2026-01-01T09:00:00+00:00"`. Pydantic's `model_json_schema()` writes the same choice as `"2026-01-01T09:00:00Z"`.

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

[`timestamp()`](#timestamp) fills a creation time and a last-saved time:

```
from datetime import datetime

from protean.fields import field, timestamp


class Article(Aggregate):
    title: str | None = field(max_length=100, default=None)
    created_at: datetime = timestamp(on="create")
    updated_at: datetime = timestamp(on="save")
```

Outside event sourcing, the constructor fills both `timestamp()` fields, and the values are equal until the first save.

The refresh of `updated_at` does not run the aggregate's `@invariant.pre` checks. So you can still save an aggregate after `close()`, even when its pre-invariant rejects changes to a closed aggregate.

See [Stamp fields on an aggregate before a save](https://docs.proteanhq.com/dev/guides/domain-behavior/message-enrichment/#aggregate-pre-persist-enrichers) for the full recipe (abstract base + timestamps + `created_by`/`updated_by`).

## `timestamp()`

`timestamp(on=...)` declares a `datetime.datetime` field whose value Protean sets from the domain clock (`domain.clock`). The value is an aware UTC `datetime`. A value object built outside a domain context takes the time from the system clock.

```
class Order(Aggregate):
    customer: str | None = field(max_length=50, default=None)
    placed_at: datetime = timestamp(on="create")
    updated_at: datetime = timestamp(on="save")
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
- When an `@invariant.post` check fails after the refresh, the `ValidationError` names the refresh in its `location`, for example `timestamp refresh of updated_at on Order`.
- `apply_hooks=False` on the DAO's `save()` skips the refresh. The deprecated `DAO.update()` and `QuerySet.update()` also take it (see the [deprecation warning](https://docs.proteanhq.com/dev/guides/change-state/retrieve-aggregates/#update)). In their place, load the aggregate, call a behaviour method, and save it with `repository.add()`.
- `Cache.add` sets each `on="save"` field of the projection before it caches the data, so the object and the cached data hold the same time.
- A process manager fills both roles when it starts. Each transition sets the `on="save"` fields again.

**Event-sourced aggregates**

On an event-sourced aggregate and its entities, the value comes from the applied event's `_metadata.headers.time`. A replay of the stored events sets the same values, whatever the clock reads at the replay.

- Before an `@apply` method runs, Protean sets the aggregate's `on="save"` fields to the event time. It sets an `on="create"` field only when the field has no value yet.
- A child that the method adds to a `list` of children or assigns to a field that holds one child takes the event time in its unset `on="create"` fields and in its `on="save"` fields. The method can add the child with a list call such as `append()`, or with an assignment of the whole list. A child added below another child takes the event time too.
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

## `datetime.time` and `datetime.timedelta`

A field annotated `datetime.time` holds a time of day. A field annotated `datetime.timedelta` holds a duration, which can be negative.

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

To convert a column that Protean 0.18 created, see the [0.19 migration guide](https://docs.proteanhq.com/dev/guides/migration/v0-19/#time-timedelta-and-set-fields-get-columns-of-their-own-type).

A filter compares the values as times and durations on every database. So `length__gt=timedelta(hours=1, minutes=30)` matches a ten-hour slot.

A `time` field that you declare on an element class, or with `field()` on a plain mixin, holds a time with no `tzinfo` or UTC offset. The field raises `ValidationError` for an aware `time`, for text with an offset, such as `"09:00:00Z"`, and for a number. The rule covers each `time` in a list, a set or a dict, on every kind of element.

A plain value over a field inherited from another Protean element, such as `opens = time(1)`, replaces only the default. The field keeps these checks. The value can come from the class body or from a plain mixin.

A choice with a `tzinfo` raises `IncorrectUsageError`. So does a default with a `tzinfo`, except in the cases below. The error comes as Python creates the class, or at `domain.init()` when the annotation holds a name that Python cannot resolve while it creates the class. In that case, the field refuses the values above from `domain.init()`.

In these cases, an aware default raises `ValidationError` when you build an instance with it:

- A default function returns the value.
- The field has a `before` Pydantic validator that returns the aware `time`, or a `wrap` validator that passes it to its handler.

A `plain` Pydantic validator replaces the check of the value. The field then keeps the value that the validator returns, including an aware `time`.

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

### Text for a `timedelta` field

A `timedelta` field raises `ValidationError` for text with a negative day count and a time other than zero, such as `"-1 day, 1:00:00"`. That text has two readings:

- **23 hours back**: Python's `str()` puts the minus on the day count only, so `str(timedelta(days=-1, hours=1))` is `"-1 day, 1:00:00"`.
- **25 hours back**: Pydantic puts the minus on the whole duration.

Write the value as an ISO 8601 duration, the [form that `to_dict()` writes](#duration-form):

| Text               | Value that the field holds     |
| ------------------ | ------------------------------ |
| `"-PT23H"`         | `timedelta(days=-1, hours=1)`  |
| `"-P1DT1H"`        | `timedelta(days=-1, hours=-1)` |
| `"-1 day"`         | `timedelta(days=-1)`           |
| `"-1:00:00"`       | `timedelta(hours=-1)`          |
| `"1 day, 1:00:00"` | `timedelta(days=1, hours=1)`   |

The rule covers a field with `choices` and each `timedelta` in a list, a set or a dict. An `update_all()` that sets the field raises `ValidationError` for such text too. It runs no Pydantic validator, so it also refuses the text on a field whose validator accepts it.

On a field without a `before`, `wrap` or `plain` Pydantic validator, a default with two readings raises `IncorrectUsageError`. The [timing table](https://docs.proteanhq.com/dev/concepts/internals/field-system/#timing-of-the-default-checks) says when the error comes.

On a field with one of these validators, Protean creates the class. The validator receives the text first, both for a default and for a value you pass. The field raises `ValidationError` when a `before` or `wrap` validator passes the text on unchanged. A `plain` validator runs in place of the rule when you build or load an element or assign to the field.

Python can fail to resolve a name in the annotation, or in the `content_type` of a `List`, while it creates the element class. The rule then applies from `domain.init()`. An element that you build before that call reads such text with the minus on the whole duration.

On an element class, two kinds of field skip the rule and read such text with the minus on the whole duration:

- **A field from a Pydantic model**: The model is not a Protean element.
- **A late name on a plain mixin**: The mixin annotates the field without `field()`. Python cannot resolve a name in the annotation while it creates the element class.

To apply the rule, declare the field on the element class.

A fact event refuses such text in its copy of the field, even when the field on the aggregate skips the rule or has a Pydantic validator that accepts the text.

## `bool`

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

## `auto()`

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

`auto()` takes the options of `field()`, apart from `default` and `default_factory`, and each option must fit the annotated type. Use `field(default_factory=...)` for a custom default. `auto()` takes no per-field identity settings.

An off-identifier `auto()` field adds no uniqueness. Pass `unique=True` when the surrogate key must be unique, with a `max_length` when the field is a `str`. Value objects reject `auto()` because they have no identity of their own.

On a concrete element, `Domain.init()` checks the annotation against the domain's `identity_type`. A `string` domain takes `str`, an `integer` domain takes `int`, and a `uuid` domain takes `uuid.UUID` or `str`. On an abstract element, `Domain.init()` accepts `str`, `int` and `uuid.UUID` under every `identity_type`.

Declare a sequence number as `field(default_factory=..., unique=True)`, as [Add a sequence number](https://docs.proteanhq.com/dev/guides/domain-definition/identity/#add-a-sequence-number) shows. Leave out `unique=True` on an event-sourced aggregate, its entities and a value object, which refuse it.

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

## Identifier fields

`identifier=True` marks the field that identifies an aggregate, an entity or a projection. Use `auto(identifier=True)` when Protean generates the value, and `field(identifier=True)` when the caller passes it. A `field(identifier=True)` with no `default_factory` is required.

The field holds a value of its annotated type. Here `user_id` is an `int`:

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

## Enum fields and `transitions`

A field annotated with an Enum class models the lifecycle states of an aggregate. The field accepts a member or a member's value, and holds the member:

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

Without `transitions`, the field enforces no transition rules. The values of the Enum are all `str` or all `int`. See [Legal field types](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#legal-field-types).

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

A refused move raises `ValidationError` with one of three messages, unless [`error_messages`](https://docs.proteanhq.com/dev/reference/fields/arguments/#error_messages) replaces the text:

| Move                                                                                   | Message                                                                                                                           |
| -------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| To a state outside the target list                                                     | `Invalid status transition from 'PLACED' to 'SHIPPED'. Allowed transitions: CONFIRMED, CANCELLED`                                 |
| Out of a terminal state                                                                | `Invalid status transition from 'DELIVERED'. 'DELIVERED' is a terminal state with no allowed transitions`                         |
| To the current state, when the state is a key of the map and not among its own targets | `Re-entry into 'DRAFT' is not allowed. If this operation should be idempotent, add 'DRAFT' to its own target list in transitions` |

A state with an empty target list, such as `APPROVED: []`, refuses every move too. It gives the first message, with nothing after `Allowed transitions:`, or the third.

These paths differ from a single assignment:

- **First value.** A move from `None` is always allowed.
- **`atomic_change` block.** Protean checks one move for each status field when the block ends. See [Transitions in an `atomic_change` block](#transitions-in-atomic-change).
- **Replay of stored events.** Protean checks no move. After the last event it checks the aggregate's fields and `post` invariants once.

### Transitions in an `atomic_change` block

An `atomic_change` block checks the move from the state at entry to the state at exit, and leaves the states between them unchecked. The check covers the fields with `transitions` of the aggregate and of its child entities, including a child added or removed inside the block. For a child added inside the block, the check starts from its state when it was added. An illegal move raises `ValidationError` and restores the aggregate and its children to their state at entry.

A field with the same value at both ends passes.

A block inside another block checks its own moves when it ends, and the outer block then checks the whole move. An `@apply` method that `raise_()` calls runs in its own block, so Protean checks the move of each event.

### Programmatic checking

Use `can_transition_to()` to check whether a transition is valid without raising `ValidationError`:

```
# fragment
with domain.domain_context():
    order = Order()
    order.status = OrderStatus.PLACED

order.can_transition_to("status", OrderStatus.SHIPPED)  # False
order.can_transition_to("status", OrderStatus.CONFIRMED)  # True
```

The method raises `IncorrectUsageError` when the field name is not a field of the class.

### Rules for a `transitions` map

Protean checks the declaration when it creates the class:

- The annotation must be an Enum class, alone or with `| None`. Any other annotation raises `IncorrectUsageError`.
- Every key and every target must be a member of the annotated Enum. A string or a member of another Enum raises `IncorrectUsageError`. mypy and pyright also report a map whose members belong to another Enum.
- The declaration must be a mapping. Any other value, such as `[]`, raises `IncorrectUsageError`.
- Each value in the map must be an iterable of states, such as a list, tuple or set. A `str`, a `bytes` value or a value that is not iterable raises `IncorrectUsageError`.

### Elements that refuse a transition map

Commands, events, queries and value objects never change after they are built. A transition map on one of their fields raises `IncorrectUsageError` when the class is created.

Projections and process managers enforce the map on each assignment after they are built. A repository load, and a process manager rebuilt from its transition events, restore the stored state without the check.

Refer to the [Status Transitions](https://docs.proteanhq.com/dev/guides/domain-behavior/status-transitions/index.md) guide for the steps to declare a map and change a status.

## JSON forms

`to_dict()` writes each type in one JSON form. The form is the same for a field value, a list item, a set item, a dict value and a value object's field. Event and command payloads carry the same forms. A SQL database stores each value of a `dict[str, T]` field in the same form. When a custom database model maps a list field or a `dict[str, T]` field to its own column type, such as a `TypeDecorator`, the column type receives the JSON form on a save, in `update_all()` and in `claim()`.

On an element that keeps the [default model configuration](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#pydantic-validators-and-settings), the constructor reads the JSON form of each type in the table below. When each value object and entity that `Order` holds also keeps that configuration, `Order.from_dict(order.to_dict(), rebuild=True)` rebuilds equal field values, with the exceptions listed below.

Three kinds of field follow their own declaration, on the element and on each value object and entity that it holds:

- **A field with a [`converter`](https://docs.proteanhq.com/dev/reference/fields/custom-fields/index.md):** it reads what its converter accepts.
- **A field that the element takes from a Pydantic model that is not a Protean element:** it reads what that model's field accepts.
- **A field with a Pydantic `@field_validator` or `@validator`:** the validator runs again on a rebuild, and it can refuse or change the value.

A field does not read back an equal value from the JSON form of these values:

- **A `time` or a `datetime` with a UTC offset in seconds, such as `+00:00:30`:** a field that skips the [`time` checks](#time-and-timedelta) or the [`datetime` rule](#datetime) can hold it.
- **An infinite `Decimal` in a field with `choices`:** the field refuses the text of its own choice.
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
- A field declared without `field()` whose annotation holds a name that Python cannot resolve while it creates the class, such as the alias `Blob = bytes` defined later in the module. When a `type` statement defines the name, as in `type Blob = bytes`, the field skips the rule only until `domain.init()`.

When the element keeps the [default model configuration](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#pydantic-validators-and-settings) and the field has no constraint or validator, such a field encodes the text as UTF-8. It holds `b"AP9oaQ=="` for the text `"AP9oaQ=="`. To apply the rule, declare the field on the element class with `field()`.

### Column type of a `bytes` field

A SQL database stores a `bytes` field in a binary column. A `bytes` field with `choices` and a `bytes` field of an embedded value object get the same column:

| Database          | Column           |
| ----------------- | ---------------- |
| PostgreSQL        | `BYTEA`          |
| SQLite            | `BLOB`           |
| MySQL and MariaDB | `LONGBLOB`       |
| SQL Server        | `VARBINARY(max)` |

A `list`, `set` or `dict` stores its `bytes` items as base64 text.

MySQL, MariaDB and SQL Server cannot index the whole binary column. Protean raises `IncorrectUsageError` for a `bytes` field with `unique=True` when it builds the model for one of these databases. The error names the field and the class. The check skips a field when a [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) declares the type of its column. Declare a sized type, such as `VARBINARY(64)`. An `Index` over a `bytes` field raises the same error, unless the model declares a sized column for the field. PostgreSQL and SQLite accept a unique `bytes` field and an `Index` over one.
