# Common Arguments

Applies to: DDD · CQRS · Event Sourcing

## `description`

A long form description of the field. This value can be used by database adapters to provide additional context to a field.

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Building(Aggregate):
    permit: list[str] = field(description="Licences and Approvals")
```

## Required fields

A field, such as `name: str` or `name: str = field()`, is required unless it has a default, is declared with `auto()` or `timestamp()`, or sets [`init=False`](#init). A required field refuses a missing value. A required `str` that accepts no `None` also refuses an empty string, and a required `list`, `set` or `dict` refuses an empty collection. Setting `min_length=0` allows the empty value. [Defining fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#plain-type-style) lists the cases. `field()` takes no `required` argument and raises `TypeError` for it.

```
from protean import Aggregate, Domain

domain = Domain()


class Person(Aggregate):
    name: str
```

When you leave the field blank or give it no value, Protean raises a `ValidationError`:

```
In [1]: p = Person()
...
ValidationError: {'name': ['is required']}
```

## `identifier`

If True, the field is an identifier for the entity, like a *primary key* in an RDBMS.

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    email: str = field(identifier=True, max_length=255)
    name: str
```

The field is validated to be unique and non-blank:

```
In [1]: from protean.utils.reflection import declared_fields

In [2]: p = Person(email='john.doe@example.com', name='John Doe')

In [3]: declared_fields(p)["email"].identifier
Out[3]: True

In [4]: p = Person(name='John Doe')
...
ValidationError: {'email': ['is required']}
```

An aggregate, an entity and a projection each have one identifier. When the class declares none, Protean adds a field named `id` as its identifier. Protean adds no `id` to a class that passes `abstract=True` in its class statement, as in `class Base(Projection, abstract=True)`, or to an aggregate or entity declared with `auto_add_id_field=False`.

A field named `id` on an aggregate, an entity or a projection is always the identifier. Declaring `id` without `identifier=True` raises `IncorrectUsageError` when the class is created. Mark `id` with `identifier=True`, or rename the field. Commands and events may declare an `id` field with no role.

Protean generates a value for the added `id` and for an [`auto()`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#auto) field when the caller passes none. Any other identifier field, such as `email` above, is required unless it has a `default_factory`. The [`identity_strategy`](https://docs.proteanhq.com/dev/reference/configuration/#identity_strategy) setting picks how Protean generates the value, and [`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type) picks its type. With the default settings, the value is a UUID string.

A SQL database stores the identifier in a `NOT NULL` column. On SQLite, a table created before 0.19 keeps its nullable column, and schema autogenerate does not report it.

An identifier cannot change once it is set. Assigning another value raises `InvalidOperationError`:

```
In [1]: p = Person(email='john.doe@example.com', name='John Doe')

In [2]: p.email = 'jane.doe@example.com'
...
InvalidOperationError: Identifiers cannot be changed once set
```

On an event-sourced aggregate, an assignment to the identifier outside an `@apply` method raises `IncorrectUsageError`, as an assignment to any other field does.

### Identifiers declared with `field()`

Protean checks each identifier declared with `field(identifier=True)` or `auto(identifier=True)` when the class is created. It raises `IncorrectUsageError` when the declaration breaks one of these rules:

- The annotation is exactly `str`, `int` or `uuid.UUID`. Protean refuses any other type, `bool`, a `StrEnum`, a subclass of `str` and a value object included.
- The annotation does not accept `None`. Protean refuses `str | None` and `Optional[str]`.
- A `field(identifier=True)` takes no `default`, and `default=None` counts as one. A default gives every object the same identity.

Registration also raises `IncorrectUsageError` for a `str` identifier with no `max_length` on a concrete aggregate, entity or database-backed projection. An `auto()` identifier on the `uuid` strategy is exempt. See [Defining fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/index.md) for the full rule.

`auto()` takes no `default` argument. An `auto()` call that passes one raises `TypeError`.

```
import itertools

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Sales")

_order_numbers = itertools.count(1)


def next_order_id() -> str:
    return f"A-{next(_order_numbers)}"


class Customer(Aggregate):
    email: str = field(identifier=True, max_length=254)
    name: str


class Order(Aggregate):
    order_id: str = field(identifier=True, max_length=20, default_factory=next_order_id)
    total: float = 0.0
```

`Customer` takes its identifier from the caller. A `Customer` built with no `email` raises `ValidationError`, and so does `Customer._create_new()`. `Order` calls `next_order_id` for each new object that gets no `order_id`.

## `default` and `default_factory`

The default value for the field if no value is provided.

`default` takes a value. `default_factory` takes a function of no arguments, and Protean calls the function every time it creates an object that gets no value for the field.

Protean checks a `default` when it creates the class. A `default` that the field rejects raises `IncorrectUsageError`. [Defining fields](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#plain-type-style) lists the defaults Protean refuses. Protean validates the function's return value the same as a value the caller passes. A return value that the field rejects raises `ValidationError` when the object is created. An `int` field stores a default of `"3"` as `3`.

```
from datetime import UTC, datetime

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

publishing = Domain()


def utc_now():
    return datetime.now(UTC)


class Post(Aggregate):
    title: str | None = field(max_length=50, default=None)
    created_at: datetime = field(default_factory=utc_now)
```

```
In [1]: post = Post(title='Foo')

In [2]: post.to_dict()
Out[2]:
{'title': 'Foo',
 'created_at': '2024-05-09T00:58:10.781744+00:00',
 'id': '4f6b1fef-bc60-44c2-9ba6-6f844e0d31b0',
 '_version': -1}
```

### Mutable object defaults

A `list`, `dict` or `set` as `default` raises `IncorrectUsageError`. Pass a function that builds a new one as `default_factory`. `default_factory=list` gives each instance its own empty list.

For example, to give a list field a default list of topics, use a function:

```
from typing import Any

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

domain = Domain()


def standard_topics():
    return ["Music", "Cinema", "Politics"]


class Adult(Aggregate):
    name: str | None = field(max_length=255, default=None)
    topics: list[Any] = field(default_factory=standard_topics)
```

Initializing an Adult aggregate will populate the defaults correctly:

```
In [1]: adult = Adult(name="John Doe")

In [2]: adult.to_dict()
Out[2]:
{'name': 'John Doe',
 'topics': ['Music', 'Cinema', 'Politics'],
 'id': '14381a6f-b62a-4135-a1d7-d50f68e2afba',
 '_version': -1}
```

### Lambda expressions

You can use lambda expressions to specify an anonymous function:

```
import random

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

domain = Domain()

dice_sides = [4, 6, 8, 10, 12, 20]


class Dice(Aggregate):
    sides: int = field(default_factory=lambda: random.choice(dice_sides))

    def throw(self):
        return random.randint(1, self.sides)
```

```
In [1]: dice = Dice()

In [2]: dice.to_dict()
Out[2]: {'sides': 6, 'id': '0536ade5-f3a4-4e94-8139-8024756659a7', '_version': -1}

In [3]: dice.throw()
Out[3]: 3
```

Use a lambda when the default needs to call a function with parameters.

## `unique`

Indicates if the field values must be unique within the repository. If `True`, this field's value is validated to be unique among all entities.

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    name: str
    email: str | None = field(max_length=255, unique=True, default=None)
```

The database layer enforces this field's integrity when the repository persists an entity. If an entity instance specifies a duplicate value in a field marked `unique`, a `ValidationError` will be raised:

```
In [1]: p1 = Person(name='John Doe', email='john.doe@example.com')

In [2]: domain.repository_for(Person).add(p1)
Out[2]: <Person: Person object (id: b2c592d5-bd78-4e1e-a9d1-eea20ab5374a)>

In [3]: p2 = Person(name= 'Jane Doe', email='john.doe@example.com')

In [4]: domain.repository_for(Person).add(p2)
ERROR: Failed saving entity because {'email': ["Person with email 'john.doe@example.com' is already present."]}
...
ValidationError: {'email': ["Person with email 'john.doe@example.com' is already present."]}
```

A save of a new object raises this error on every provider. The deprecated query `update()` and `DAO.update()` raise it too. The error is keyed on the field name, also when the column has a [stored name of its own](https://docs.proteanhq.com/dev/reference/domain-elements/element-bases/#renamed-columns).

When you change the field on a loaded object and save the object, the result depends on what the field holds:

- **A value object:** Protean checks the value, and the save raises `ValidationError` on every provider.
- **Any other value:** Protean does not check the value. On a SQL database, the unique constraint refuses the row and the save raises `TransactionError`. The memory and Elasticsearch databases have no unique constraint, so they store both records.

An event-sourced aggregate and its entities cannot declare `unique=True` on a field other than the identifier. The event store keeps one stream per aggregate. It has no lookup across streams, so it cannot check that a value appears in only one aggregate. Protean raises `IncorrectUsageError` when you register an event-sourced aggregate with such a field. For a field on one of its entities, `domain.init()` raises the error.

A concrete aggregate, entity or projection cannot declare `unique=True` on a field that can hold a dict, a list or a set. `domain.init()` raises `IncorrectUsageError` for such a field, and for an [`Index`](https://docs.proteanhq.com/dev/reference/domain-elements/indexes/index.md) with `unique=True` that names one as a key. The error is the same on every database, the memory database included.

An index key that names a nested value object raises the same error when a field of that value object, or of a value object nested in it, can hold a dict, a list or a set. Protean stores a nested value object in one column, and no SQL database can enforce uniqueness by the value of a collection inside it.

The column that Protean creates for a dict cannot enforce uniqueness by the dict's value on any SQL database. SQLite, for example, compares the stored JSON text, so it accepts a second dict with the same keys in another order. MySQL, MariaDB and SQL Server cannot index the column that Protean creates for a list or a set.

To refuse a repeated member of a list or a set, store one record per member. A composite unique index then refuses the second record with the same pair:

```
from protean import Aggregate, Domain, Index
from protean.fields import field

domain = Domain(name="Clubs")


class Membership(Aggregate, indexes=[Index("team_id", "user_id", unique=True)]):
    team_id: str = field(max_length=36)
    user_id: str = field(max_length=36)
```

Saving a second membership with the same team and user raises `ValidationError`.

For a dict, hold the keys that must be unique in a value object with required fields. Do the same for a list with a fixed number of parts, such as a start and an end. Declare the value object field on the aggregate, entity or projection itself with `unique=True`:

```
from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain(name="Theatre")


class Seat(ValueObject):
    row: str = field(max_length=2)
    number: int


class Ticket(Aggregate):
    holder: str = field(max_length=50)
    seat: Seat = field(unique=True)
```

Two tickets can share a row or a number. Saving a second ticket with the same row and number raises `ValidationError`.

When a value object has two or more fields that are not `@computed`, a SQL database holds a `UNIQUE` constraint over their columns, here `seat_row` and `seat_number`. A value object with one such field gets a unique column. A [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) that declares this one column without renaming it must set `unique=True` on it. A value object with no such field gets no constraint, and the repository check alone applies.

When two saves of the same value run at once, both can pass the repository's check. The database then refuses the second, and the save raises `TransactionError`. The memory and Elasticsearch databases have the repository check alone. On SQL Server, a value that differs from a stored one only in letter case also raises `TransactionError`, as [String columns used as keys](https://docs.proteanhq.com/dev/reference/adapters/database/mssql/#string-columns-used-as-keys) explains.

A concrete aggregate, entity or projection can declare `unique=True` on a value object field only when every field of the value object that is not `@computed` fits in the constraint. `domain.init()` raises `IncorrectUsageError`, on every database, when one of these fields:

- accepts `None`. SQL databases differ on whether two values with an empty column are equal. `code: str | None = field(max_length=5, default="a")` accepts `None` too. `code: str = field(max_length=5, default="a")` passes.
- holds another value object, a dict, a list or a set.
- is annotated `str` and has no `max_length`.
- is annotated with a class whose `serializer` returns `str`. Such a field takes no `max_length`.

MySQL, MariaDB and SQL Server cannot index a column with no bounded length. Protean generates such a column for these fields:

- a `bytes` field
- an Enum field with `str` values

When a unique value object has one of these fields, Protean raises `IncorrectUsageError` as it builds the element's model for one of these databases. To use the field, declare a bounded type for its column, such as `VARBINARY(n)` for `bytes`, in a [custom database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md). [MySQL](https://docs.proteanhq.com/dev/reference/adapters/database/mysql/#string-columns-used-as-keys) and [SQL Server](https://docs.proteanhq.com/dev/reference/adapters/database/mssql/#string-columns-used-as-keys) list their other limits.

PostgreSQL allows 32 columns in a key. It refuses to store a value whose key is over 2704 bytes, and the save raises `TransactionError`.

The error from `domain.init()` names the field and the value object's field. When a value object needs such a field, move the fields that identify the value into a value object of their own, and declare `unique=True` on that one.

The value object field itself can accept `None`, as in `seat: Seat | None = field(unique=True)`, with or without `default=None`. SQLite, PostgreSQL, MySQL and MariaDB store any number of records with no value. SQL Server stores one, because it counts two `NULL` values as equal in a unique constraint.

[Persist Aggregates](https://docs.proteanhq.com/dev/guides/change-state/persist-aggregates/index.md) shows how a repository saves an aggregate.

## `choices`

The values a field accepts. A field annotated with an `Enum` class accepts the values of its members, and holds the member:

```
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class BuildingStatus(Enum):
    WIP = "WIP"
    DONE = "DONE"


class Building(Aggregate):
    name: str | None = field(max_length=50, default=None)
    floors: int | None = None
    status: BuildingStatus | None = None
```

The choices are enforced when the field is initialized or updated:

```
In [1]: building = Building(name="Atlantis", floors=3, status="WIP")

In [2]: building.to_dict()
Out[2]:
{'name': 'Atlantis',
 'floors': 3,
 'status': 'WIP',
 'id': 'c803c763-32d7-403f-b432-8835a258430e',
 '_version': -1}

In [3]: building.status = "COMPLETED"
...
ValidationError: {'status': ["Input should be 'WIP' or 'DONE'"]}
```

`field()` takes `choices` as a list of values of the annotated type:

```
# fragment
class Shirt(Aggregate):
    size: str = field(choices=["S", "M", "L"])
```

When Protean creates the class, it checks the type of each choice. It removes `| None` from the annotation and compares the type exactly, so a subclass fails. A choice of another type raises `IncorrectUsageError`, and the message names the field and the first such choice. The check refuses these declarations:

| Declaration                                         | Choice at fault                     |
| --------------------------------------------------- | ----------------------------------- |
| `count: int = field(choices=[True, 1])`             | `True`, a `bool`                    |
| `ratio: float = field(choices=[1, 2.5])`            | `1`, an `int`                       |
| \`size: str                                         | None = field(choices=["S", None])\` |
| `day: date = field(choices=[datetime(2026, 1, 1)])` | the `datetime` value                |

On a SQL database, a field with `choices` gets the column of its annotated type. `int` choices give an integer column, and `str` choices with `max_length=20` give `VARCHAR(20)`.

On an element that keeps the [default model configuration](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#pydantic-validators-and-settings), a field with `choices` reads the same text as the field without them. The field compares the parsed value with each choice and holds the choice that is equal:

```
# fragment
class Ticket(Aggregate):
    price: Decimal = field(
        precision=19, scale=4, choices=[Decimal("1.50"), Decimal("2.00")]
    )
```

`Ticket(price="2.0")` holds `Decimal("2.00")`. Text that does not parse, and text of a value outside the choices, raises `ValidationError`. A fact event reads the text of a choice too. A number for a `time`, `date`, `datetime` or `timedelta` field with `choices` also raises `ValidationError`.

On an element whose `model_config` sets `strict=True`, a `Decimal`, `date`, `timedelta`, `int`, `float` or `bool` field with `choices` refuses text, and so does a field over an Enum of `int` values. A `time` field, a `datetime` field and a field over an Enum of `str` values still read it. On any element, a field annotated with an Enum of `int` values reads text only when the Enum subclasses `int`, as an `IntEnum` does.

An `int` choice below `-2**63` or above `2**63 - 1` is an exception. When another choice of the field is within that range, the field refuses the large `int`, as a number and as text. `field(choices=[1, 10**30])` refuses `10**30`, and `field(choices=[10**30, 10**31])` accepts both choices.

A list item, a set item and a dict value take their choices from an Enum or a shared type. See [Items with `choices`](https://docs.proteanhq.com/dev/reference/fields/container-fields/#items-with-choices).

`field()` refuses three more forms of `choices` with `IncorrectUsageError`:

- **An `Enum` class:** annotate the field with the Enum instead, as in `level: Priority`.
- **A tuple or a set:** pass a list, as in `choices=["S", "M"]`.
- **An empty list:** the field would accept no value.

`choices` also raises `IncorrectUsageError` on a type that no value has exactly:

- **A `list`, `set` or `dict` type, or a union of `list` and `dict` types such as `dict[str, Any] | list[Any]`:** annotate the items with an Enum instead, as in `sizes: list[Size]`.
- **Any other union, such as `int | str`, `Any`, a `Literal` or a `NewType`:** annotate the field with one type, such as `str` or `int`.

## Stored name

The database stores a field under the field's name. To store it under another name, declare the name on a [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column):

```
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

domain = Domain()


class Person(Aggregate):
    email: str | None = field(max_length=255, unique=True, default=None)
    name: str


class PersonMemoryModel(DatabaseModel, part_of=Person, database_type="memory"):
    name = "fullname"
```

Protean persists the value under `fullname` instead of `name`. `attributes()` lists the field as `name`.

```
In [1]: from protean.utils.reflection import declared_fields, attributes

In [2]: list(declared_fields(Person))
Out[2]: ['email', 'name', 'id']

In [3]: list(attributes(Person))
Out[3]: ['email', 'name', 'id', '_version']
```

## `validators`

Additional validators to apply to the field value.

Validators are [callable `Class` instances](https://docs.python.org/3/reference/datamodel.html#class-instances) that are invoked whenever a field's value is changed.

```
from typing import Any

from protean import Aggregate, Domain
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class EmailDomainValidator:
    def __init__(self, domain="example.com"):
        self.domain = domain
        self.message = f"Email does not belong to {self.domain}"

    def __call__(self, value: str) -> Any:
        if not value.endswith(self.domain):
            raise ValidationError(self.message)


class Employee(Aggregate):
    email: str = field(
        identifier=True,
        max_length=255,
        validators=[EmailDomainValidator("mydomain.com")],
    )
```

If the field value fails a validator, Protean raises a `ValidationError` with the validator's custom error message. A validator that raises a dict has its keys joined to the field name with a dot. [Error shape](#error-shape) lists each form.

```
In [1]: e = Employee(email="john@mydomain.com")

In [2]: e.to_dict()
Out[2]: {'email': 'john@mydomain.com', '_version': -1}

In [3]: e2 = Employee(email="john@otherdomain.com")
...
ValidationError: {'email': ['Email does not belong to mydomain.com']}
```

A validator raises `ValueError` or `ValidationError`. Only a `ValidationError` carries error codes and dict messages. A `ValueError` gives its string as the message under the field name, on a value object field too.

Protean runs the validators of a field in the order of the list. On a simple field such as `str` or `int`, and on a value object field, the first failure stops the run. A child entity field runs every validator and reports each failure. An example of such a field is `items: list[OrderItem]`.

`protean.fields.validators` holds ready-made validators: `MinLengthValidator`, `MaxLengthValidator`, `MinValueValidator`, `MaxValueValidator`, `RegexValidator` and `PatternValidator`.

### Error shape

`e.messages` on the raised `ValidationError` is a plain `dict` that maps a key to a list of message strings, on every field that runs validators. A validator that raises a string or a list of strings puts them under the field name.

On a simple field and on a value object field, a validator that raises a dict has each of its keys joined to the field name with a dot. A dict nested inside it, or inside a list, is joined the same way. An empty dict or list goes under the field name as its string form, so the field still fails. For a field named `address`:

| The validator raises                          | `e.messages`                    |
| --------------------------------------------- | ------------------------------- |
| `ValidationError("has x")`                    | `{'address': ['has x']}`        |
| `ValidationError(["m1", "m2"])`               | `{'address': ['m1', 'm2']}`     |
| `ValidationError({"code": ["a", "b"]})`       | `{'address.code': ['a', 'b']}`  |
| `ValidationError({"code": {"inner": ["m"]}})` | `{'address.code.inner': ['m']}` |

A code the validator passes, as in `ValidationError("has x", code="PRT-X")`, appears in `e.codes`. Each code appears once, however many validators raise it.

A child entity field, single or a list, drops the dict keys and the codes. `e.codes` is empty when one of its validators fails. For a field declared as `items: list[OrderItem]`:

| The validator raises                           | Result                                          |
| ---------------------------------------------- | ----------------------------------------------- |
| `ValidationError({"code": ["a", "b"]})`        | `{'items': ['a', 'b']}`                         |
| `ValidationError({"code": {"inner": ["m"]}})`  | `{'items': ['inner']}`, without the message `m` |
| `ValidationError({})` or `ValidationError([])` | No error. The field accepts the value           |

In a validator for such a field, raise a string or a list of strings.

When several fields fail while an aggregate or an entity is constructed, the error lists every failing simple field and value object field. A keyword with a value object column name, such as `address_city`, appears in the same error with the message `Pass address=Address(...) instead`. An attribute assignment raises on the field being set, so the error holds that one field. An update through the repository's DAO assigns each value in turn and reports every failing field, with its codes.

`from_dict` builds each nested dict before the aggregate's own validators run. When a field of the nested object fails, the form of the outer field sets the key. For an outer field named `address` and a failing `city`:

| Outer field                                                           | Error key      |
| --------------------------------------------------------------------- | -------------- |
| A field annotated with a child entity                                 | `address.city` |
| A field annotated with a value object, such as `address: Address`     | `city`         |
| A list, a set or a dict of value objects, or a list of child entities | `city`         |

The error keeps the codes that the nested object raised.

## `error_messages`

A dictionary of texts that replace the default validation messages. Each key is the `field()` argument that declares the check, such as `max_length`, `min_value`, `pattern` or `choices`. The text under a key replaces the default message of that check only.

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Building(Aggregate):
    name: str = field(max_length=50, error_messages={"required": "Name the building"})
    floors: int = field(
        min_value=1,
        error_messages={"min_value": "A building has at least {min_value} floor"},
    )
```

```
In [1]: Building(floors=2)
...
ValidationError: {'name': ['Name the building']}

In [2]: Building(name="Atlantis", floors=0)
...
ValidationError: {'floors': ['A building has at least 1 floor']}
```

A field takes a key only when it declares the check. The placeholder column names the one value a text under the key may write in braces.

| Key            | The field declares                       | Placeholder writes                            |
| -------------- | ---------------------------------------- | --------------------------------------------- |
| `max_length`   | `max_length`                             | `{max_length}`: the limit                     |
| `min_length`   | `min_length`                             | `{min_length}`: the limit                     |
| `min_value`    | `min_value`                              | `{min_value}`: the bound                      |
| `max_value`    | `max_value`                              | `{max_value}`: the bound                      |
| `greater_than` | `greater_than`                           | `{greater_than}`: the bound                   |
| `less_than`    | `less_than`                              | `{less_than}`: the bound                      |
| `precision`    | `precision`                              | `{precision}`: the digit count                |
| `scale`        | `scale`                                  | `{scale}`: the decimal place count            |
| `pattern`      | `pattern`                                | `{pattern}`: the regular expression           |
| `choices`      | `choices`                                | `{choices}`: the Python `repr` of the list    |
| `transitions`  | `transitions`                            | `{transitions}`: the Python `repr` of the map |
| `unique`       | `unique=True` or `identifier=True`       | none                                          |
| `frozen`       | `frozen=True`                            | none                                          |
| `required`     | a required check or an empty-value floor | none                                          |
| `type`         | any field except a child entity          | none                                          |

On a `str`, `max_length` and `min_length` also cover the length check that runs after sanitizing. On a list, a set or a dict, they cover the item or key count.

Two keys name no single argument:

- **`required`:** covers a missing value, `None`, and an empty value on a field that refuses one. A `str` field with no `| None` refuses an empty string, with or without a default. A `list[str]` or `set[str]` field refuses an empty item. When the field also declares `min_length`, a value shorter than `min_length` takes the `min_length` text. An empty item of a `list[str]` or `set[str]` takes the `required` text whatever bounds the field declares.
- **`type`:** covers a value that does not convert to the field's type, an item of the wrong type in a collection, and `None` on a field that has no `required` check. On a field with `choices`, a value of the wrong type takes the `type` text, and a value of the right type outside the list takes the `choices` text.

The keys `frozen`, `transitions` and `unique` replace the message of an assignment to a frozen field, a refused status move and a duplicate value at save. A message that a function in `validators` raises keeps its own text.

The text `"At most {max_length} characters"` reads `At most 50 characters` on a field that declares `max_length=50`. Write `{{` and `}}` for a literal brace.

Protean raises `IncorrectUsageError` when the class is created in these cases:

- A key names a check the field does not declare.
- A text names a placeholder its key does not take.
- A text does not format, such as one with an unbalanced brace.

A check without a text under its key keeps its default message.

## `renamed_from`

The old name (or a list of old names) this field was renamed from. Declaring a rename lets a stored payload written under the old key deserialize into the renamed field without an upcaster.

```
class Order(Aggregate):
    order_id: str = auto(identifier=True)


class OrderPlaced(Event, part_of=Order):
    order_id: str = field(identifier=True)
    # single old name
    customer_name: str | None = field(renamed_from="name", default=None)
    # or a list of aliases
    total: float | None = field(renamed_from=["amount", "sum"], default=None)
```

When a stored `OrderPlaced` payload carries the old `name` key, Protean loads the value into `customer_name`. If a payload carries both keys, Protean keeps the value under the current name. Protean drops any stale alias keys. Protean also writes the rename into the IR, so `protean ir diff` reports a safe `field_renamed` change instead of a breaking remove + add on a command, an event, a value object, or an event-sourced aggregate and its entities. That entry is for the element that declares the field. When you rename an entity field, the command also reports a breaking `field_removed` on each fact event that holds an unregistered [value object built from the entity](https://docs.proteanhq.com/dev/reference/compatibility/#value-objects-built-from-an-entity). On an aggregate that is not event-sourced and its entities, and on a projection, a field with a column is safe to rename only when the element has a database model and each of its database models keeps the [stored name](https://docs.proteanhq.com/dev/reference/compatibility/#stored-names). The rename can still be breaking when only one of the two IRs holds one of the element's database models, because the check compares that model with the field's default stored name in the other IR. A field annotated with child entities, such as `items: list[Item]`, has no column, so its rename is safe there too. On an event, a rename that moves a Protobuf field number within one `__version__` is also reported as a breaking `field_number_changed` change. The generated Avro schema carries an `aliases` entry, so an external Avro consumer resolves the old name on the wire. See [Evolving Events Over Time](https://docs.proteanhq.com/dev/guides/evolving-events/index.md) for the end-to-end workflow and [Event Versioning and Evolution](https://docs.proteanhq.com/dev/patterns/event-versioning-and-evolution/index.md) for the strategies behind it.

## `init`

`init=False` marks a field that the class's own methods set. The default is `True`. `Order` sets `status` and `placed_at` in its `place()` method:

```
import datetime
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Ordering")


class OrderStatus(Enum):
    DRAFT = "DRAFT"
    PLACED = "PLACED"


class Order(Aggregate):
    customer: str = field()
    status: OrderStatus = field(default=OrderStatus.DRAFT, init=False)
    placed_at: datetime.datetime | None = field(init=False)

    def place(self) -> None:
        self.status = OrderStatus.PLACED
        self.placed_at = datetime.datetime.now(datetime.UTC)
```

A new `Order` holds `OrderStatus.DRAFT` in `status` and `None` in `placed_at`. A field with `init=False` and an annotation that accepts `None` is optional, so it starts as `None` when it has no default.

A field with `init=False` needs a `default`, a `default_factory` or `| None`. A frozen field with `init=False` follows the stricter rule in [`frozen`](#frozen). When a field has none of them, Protean raises `IncorrectUsageError` at class creation, and the message names the field and its class. A subclass inherits the flag with the field. A `timestamp()` field needs none of them, because its time role supplies the value. Outside event sourcing, Protean fills it from the clock.

The constructor refuses a field with `init=False`. `Order(status=OrderStatus.PLACED)` raises `TypeError`. The message names the class, the field and `init=False`. The constructor of every element that declares fields runs this check. A value object's `replace()` raises the same `TypeError` for such a field. When you leave the field out, the copy keeps its current value.

On an entity, an aggregate, a projection or a process manager, a method sets the field by assignment. Protean validates the assigned value as it does for any other field. On an entity or an aggregate, the assignment also runs the invariants. A value object, an event, a command and a query are immutable, so the field keeps the value it starts with.

When Protean loads an element from a repository, the event store, a snapshot or a cache, it keeps the stored value of the field. The check is off while Protean builds the loaded element, and that includes every element built inside the load, such as an embedded value object.

## `frozen`

`frozen=True` refuses every assignment to the field after the element is built. The default is `False`. `Account` records the channel a customer signed up through:

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Accounts")


class Account(Aggregate):
    email: str = field(max_length=254)
    signup_channel: str = field(max_length=20, frozen=True)
```

The constructor and a repository load set `signup_channel`. A later `account.signup_channel = "store"` raises `ValidationError` with `messages` equal to `{"signup_channel": ["is frozen and cannot be changed"]}`, and the field keeps `"web"`. Assigning the value the field already holds raises too. The check runs before the identifier check, a `transitions` check, Pydantic validation and the invariants.

An aggregate, an entity, a projection and a process manager refuse the write. They refuse `del` on the field with the same `ValidationError`. On an aggregate, an entity or a projection, an in-place change to a frozen `list`, `dict` or `set` field, such as `tags.append(...)`, counts as an assignment and raises the same error. On a process manager, that in-place change passes. A list or dict nested under `Any` in a loaded process manager is read-only, as is a whole value that breaks a rule of its field. See [In-place changes](https://docs.proteanhq.com/dev/reference/fields/container-fields/#in-place-changes).

On an event-sourced aggregate, an `@apply` handler of that aggregate sets a frozen field on the aggregate or on its child entities, on the live path and in replay. The handler can also set the field on a child it has built and not yet added. On an event-sourced aggregate, a write outside a handler raises `IncorrectUsageError` before the frozen check runs. A handler write to a frozen field of another aggregate, a projection or a process manager raises too.

`timestamp(on="save", frozen=True)` raises `IncorrectUsageError`, because the value changes on every save.

Protean builds a process manager from its start event and rebuilds it from its stored transitions. The build sets a frozen field to its default and the identifier field to the correlation value. A rebuild sets the stored values. Every handler write to a frozen field raises. So a frozen field with no default holds `None`, with two exceptions. The identifier field holds the correlation value. A `timestamp(on="create")` field holds the clock time of the start.

A value object, a command, an event and a query never change after they are built. Each raises `IncorrectUsageError` at class creation when a field declares `frozen=True`. A field with `frozen=True` and `init=False` needs a `default` or a `default_factory`. Protean raises `IncorrectUsageError` at class creation when it has neither, also when the annotation accepts `None`. An `auto()` field generates its value, so it needs neither. On an aggregate, an entity, a projection or a process manager, a `timestamp(on="create")` field needs neither, because its time role supplies the value.

## Rule keywords on `field()`

`field()` takes the rule keywords below. When Protean creates the class, it checks that each keyword fits the annotated type. It removes `| None` from the annotation first. A keyword that does not fit raises `IncorrectUsageError`, and the message names the class, the field, the keyword and the type. Each keyword in `Product` fits its type:

```
# fragment
class Product(Aggregate):
    sku: str = field(max_length=20, pattern=r"[A-Z]{3}-\d{3}")
    quantity: int = field(greater_than=0)
    unit_price: Decimal = field(min_value=Decimal("0.01"), precision=10, scale=2)
    discount: float | None = field(default=None, less_than=1.0)
```

| Keyword                                                                     | Annotated types it fits                                                                                                                                                                                                                        |
| --------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `max_length`, `min_length`                                                  | `str`, `list`, `set`, `dict`, and a union of `list` and `dict` types, such as \`dict[str, Any]                                                                                                                                                 |
| `pattern`, `sanitize`                                                       | `str`                                                                                                                                                                                                                                          |
| `min_value`, `max_value`, `greater_than`, `less_than`                       | `int`, `float`, `Decimal`, and a class whose serializer returns one of them                                                                                                                                                                    |
| `precision`, `scale`                                                        | `Decimal`                                                                                                                                                                                                                                      |
| `transitions`                                                               | An Enum class                                                                                                                                                                                                                                  |
| `converter`, `serializer`                                                   | A [plain class](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#legal-field-types), which needs both. See [Converter and serializer](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#converter-and-serializer) |
| `identifier`                                                                | `str`, `int`, `UUID`                                                                                                                                                                                                                           |
| `default`, `default_factory`                                                | Any type except a child entity, which takes the narrower set below                                                                                                                                                                             |
| [`unique`](#unique)                                                         | Any type except a child entity. On a concrete aggregate, entity or projection, `domain.init()` refuses it later on a dict, list or set field, and on a value object field that no constraint can cover                                         |
| `validators`, `description`, `deprecated`, `renamed_from`, `init`, `frozen` | Any type                                                                                                                                                                                                                                       |
| [`choices`](#choices)                                                       | One type. It refuses `list`, `set`, `dict`, a union, `Any`, a `Literal`, a `NewType` and a class with a `converter` and a `serializer`                                                                                                         |

Protean compares the type exactly for each keyword with a listed type, so it refuses a subclass of that type. `transitions` fits any Enum class. A `bool` field takes no value bound, because `bool` subclasses `int`. An Enum that subclasses `str` takes no `max_length`.

A child entity field, such as `items: list[OrderItem]`, takes a narrower set than the table. A child list takes `min_length`, `max_length`, `validators`, `frozen`, `init`, `error_messages`, `description`, `deprecated`, `renamed_from` and `via`, and its only default is `default_factory=list`. A single child takes the same keywords except `min_length` and `max_length`, and its only default is `None`. `via` names the link on the child. Any other keyword set to a value other than its default, such as `unique=True`, raises `IncorrectUsageError`. See [Child entity annotations](https://docs.proteanhq.com/dev/reference/fields/association-fields/#child-entity-annotations). `field()` raises `TypeError` for any keyword outside this page, such as the Pydantic name `max_digits`.

### `max_length` and `min_length`

The most and the fewest characters a `str` value allows. On a `list` or a `set`, they count items. On a `dict`, they count keys. On the free-form `dict[str, Any] | list[Any]`, they count the keys of a dict value or the items of a list value. `tags: list[str] = field(max_length=2)` refuses three tags, and the error is keyed on `tags`.

A `str` field declared by its annotation with no `| None` also gets `min_length=1`, with or without a default. So does a `list`, `set` or `dict` field declared by its annotation with no default.

The IR records the counts of a collection field as `max_length` and `min_length`. The generated JSON Schema writes them as `maxItems` and `minItems` on a `list` or a `set`. It writes them as `maxProperties` and `minProperties` on a dict. On the free-form union, the JSON Schema types the value as an object, so it carries no count for a list value.

Each limit takes an `int` of zero or more, and `min_length` must not be above `max_length`. Any other value raises `IncorrectUsageError` when Protean creates the class.

### `min_value` and `max_value`

The lowest and the highest value allowed. Both bounds are inclusive, so the bound itself passes.

### `greater_than` and `less_than`

Exclusive bounds: the bound itself fails. `quantity: int = field(greater_than=0)` refuses `0` and accepts `1`:

```
In [1]: Product(sku="ABC-123", quantity=0, unit_price=Decimal("9.99"))
...
ValidationError: {'quantity': ['Input should be greater than 0']}
```

A field takes one bound on each side. Declaring both `min_value` and `greater_than`, or both `max_value` and `less_than`, raises `IncorrectUsageError`. An exclusive bound follows the same rules as `min_value`: a NaN or infinite bound raises `ValidationError` when Protean creates the class.

The IR records the bounds as `greater_than` and `less_than`. The generated JSON Schema writes them as `exclusiveMinimum` and `exclusiveMaximum`, except on a `Decimal` field, whose JSON value is a string.

### `precision` and `scale`

The total number of digits of a `Decimal` value, and the number of digits after the decimal point. Declare both or neither. See [Decimal](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#decimal) for how a value is checked and stored.

### `pattern`

A regular expression, given as a string, that the whole value must match. Protean checks the value with `re.fullmatch`, so `pattern=r"[A-Z]{3}-\d{3}"` refuses `"xABC-123"` and `"ABC-1234"`. A value that does not match raises `ValidationError`:

```
In [1]: Product(sku="abc", quantity=1, unit_price=Decimal("9.99"))
...
ValidationError: {'sku': ["String should match pattern '[A-Z]{3}-\\d{3}'"]}
```

A `None` value skips the check. A `str` field with no `| None` refuses an empty string before the check runs, because it also gets `min_length=1`. A `str | None` field and a field with `field(min_length=0)` pass an empty string to the check. When the field sanitizes its value, the check runs on the sanitized value. A `pattern` that is not a string, such as a compiled `re.Pattern`, or that does not compile, raises `IncorrectUsageError` when Protean creates the class. So does a `pattern` that opens with a global flag such as `(?i)`, because the anchored JSON Schema form cannot hold the flag.

The IR records the pattern as declared. The generated JSON Schema anchors it as `^(?:<pattern>)$`, so a JSON Schema validator also matches the whole value.

A `RegexValidator` passed in [`validators`](#validators) uses `re.search` and passes a value with a match anywhere in it.

### `sanitize`

Cleans HTML markup in a `str` value: Protean escapes each tag outside its allowed list, such as `<script>`, and keeps allowed tags such as `<b>`. Left unset, the domain's [`[field_defaults] sanitize`](https://docs.proteanhq.com/dev/reference/configuration/#field_defaults) setting decides. Protean also sanitizes the field's default. `sanitize=False` turns sanitizing off for the field even when the domain turns it on. See [`str`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#string) for how sanitizing changes length bounds.

### `transitions`

A map from each state of an Enum field to the states it may move to next. The annotation must be an Enum class, alone or with `| None`. Every key and every target must be a member of that Enum. See [Transitions](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#transitions-on-field) for the rules Protean enforces.
