# Container Fields

Applies to: DDD · CQRS · Event Sourcing

## Value objects

A field annotated with a value object class embeds the value object in an entity or in another value object.

The example embeds `Balance`:

```
from protean import Aggregate, Domain, ValueObject
from protean.fields import field

domain = Domain()


class Balance(ValueObject):
    """A composite amount object, containing two parts:
    * currency code - a three letter unique currency code
    * amount - a float value
    """

    currency: str = field(max_length=3)
    amount: float = field(min_value=0.0)


class Account(Aggregate):
    balance: Balance | None = None
    name: str | None = field(max_length=30, default=None)
```

You can provide an instance of the Value Object as input to the value object field:

```
In [1]: account = Account(
   ...:     balance=Balance(currency="USD", amount=100.0),
   ...:     name="Checking"
   ...: )

In [2]: account.to_dict()
Out[2]:
{'balance': {'currency': 'USD', 'amount': 100.0},
 'name': 'Checking',
 'id': '513b8a78-e00f-45ce-bb6f-11ef0cccbec6',
 '_version': -1}
```

### Values, columns and options

The field holds one nested value and takes an instance. A dict raises `ValidationError` that names [`from_dict`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#from_dict). Any other value that is not an instance, and `None` for a field that does not accept it, raises `ValidationError` with `Input should be an instance of Address`. `to_dict()` of an aggregate or an entity gives `None` for an optional field with no value. The database stores one column per field of the value object, such as `shipping_address_city`. Pass and read the value object as a whole:

```
# fragment
class Order(Aggregate):
    shipping_address: Address | None = None


order = Order(shipping_address=Address(city="Pune"))
order.shipping_address  # Address(city="Pune")
```

By default, each column name joins the aggregate's field name and the value object's field name with an underscore. Only the first level becomes columns, so a nested value object is stored whole in one column. For an `address` field that holds an `Address` with a nested `GeoLocation`, the default columns are:

| Aggregate field | Value object field | Database column                              |
| --------------- | ------------------ | -------------------------------------------- |
| `address`       | `street`           | `address_street`                             |
| `address`       | `city`             | `address_city`                               |
| `address`       | `zip_code`         | `address_zip_code`                           |
| `address`       | `location`         | `address_location` (the whole `GeoLocation`) |

A column is `NOT NULL` when the value object field and the inner field are both required and the annotation of the value object field does not accept `None`. The column of a nested value object is nullable when any value object field above it is optional.

To store a value object field under another column name, name `address_street` in a [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/#renaming-a-stored-column).

`Domain.init()` raises `IncorrectUsageError` when a column of the value object has the same name as the column of another declared field, of an internal field such as `_version`, or of another value object field. Rename one of the fields. An event-sourced aggregate stores the value object in its events, and `Domain.init()` makes this check on it too.

A filter, a sort and `only()` name an inner field by its path, as in `filter(shipping_address__city="Pune")`. They raise `KeyError` for the field name `shipping_address`.

On an element that stores the value object in columns, an `Address | None` field loads as `None` when every one of its columns is empty. So a saved `Address()` with every field `None` loads as `None`. An `Address` field loads as `Address()`.

On such an element, a save raises `IncorrectUsageError` when the field holds an instance of a subclass that adds fields to `Address`, because the added fields have no column. Assign an `Address`, or annotate the field with the subclass.

`field()` gives the field its options, such as `default`, `description`, `unique`, `frozen` and `init`. A keyword that fits a scalar type, such as `max_length` or `min_value`, raises `IncorrectUsageError` that names the field and the keyword:

```
# fragment
class Customer(Aggregate):
    email: Email = field(unique=True, description="Login address")
    billing_address: Address | None = field(default=None)
    addresses: list[Address] = field(default_factory=list)
```

A value object defined later in the module, or in another module, goes in quotes. Pydantic binds a quoted name that the class's module or defining function holds when the class is created. `domain.init()` resolves each name left. It looks in the names the defining function held at the class statement, then the registered value objects, then the class's module:

```
# fragment
class Order(Aggregate):
    shipping_address: "Address | None" = field(default=None)


class Address(ValueObject):
    city: str
```

Commands, events, entities, projections, queries and process managers take the same quoted names. When no class has the name, `domain.init()` raises `ConfigurationError`:

```
`Order.shipping_address` has a type annotation that names undefined `Addres`
```

`domain.init()` also raises `ConfigurationError` when two registered value objects share the name. A quoted name of a registered event, command or other element that is not a value object raises `IncorrectUsageError` on a field with no `converter` and `serializer`, because the class alone is not a legal field type. A quoted name that holds a value other than a type, such as a module constant, also raises `IncorrectUsageError`:

```
Field `stop` of `Order` is annotated `Stop | MAX_STOPS`, which does not evaluate to a type.
```

On an aggregate or entity, a quoted name of a registered entity declares a child entity field at `domain.init()`, as [Child Entity Annotations](https://docs.proteanhq.com/dev/reference/fields/association-fields/#child-entity-annotations) describes. A quoted name of a registered aggregate on an aggregate or entity raises `IncorrectUsageError`. A quoted name of a registered entity or aggregate on any other element also raises `IncorrectUsageError`. Each raises once the name resolves, when the class statement runs or at `domain.init()`.

## A value object that carries an entity's fields

A command or an event carries an entity's data in a value object that you write.

`OrderItemValueObject` declares the fields of `OrderItem` with the same `max_length` and `min_value` limits. Its `id` is optional, so the caller can leave out the identity of a new item:

```
from protean.fields import field


class Order(Aggregate):
    customer_id: str
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_id: str = field(max_length=50)
    quantity: int | None = field(min_value=1, default=None)


class OrderItemValueObject(ValueObject):
    id: str | None = None
    product_id: str = field(max_length=50)
    quantity: int | None = field(min_value=1, default=None)


class PlaceOrder(Command, part_of=Order):
    customer_id: str
    items: list[OrderItemValueObject] = field(default_factory=list)
```

See [Carry entity data in a value object](https://docs.proteanhq.com/dev/guides/domain-definition/value-objects/#projecting-entities-into-value-objects) for the full guide including round-trip conversion back to entities.

## `list`

A field annotated `list[T]` holds a list of values of the type `T`.

**Optional Arguments**

- **`max_length`**: The most items the list holds.
- **`min_length`**: The fewest items the list holds.

A `list[str]` field with `field(max_length=2)` refuses `["a", "b", "c"]` with a `ValidationError` keyed on the field. A required list refuses an empty list, unless the field sets `min_length=0`. To limit each item, use a [shared type](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#shared-field-types) as the item type.

[Legal field types](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#legal-field-types) lists the item types. A list of child entities follows [Child Entity Annotations](https://docs.proteanhq.com/dev/reference/fields/association-fields/#child-entity-annotations).

```
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class User(Aggregate):
    email: str = field(max_length=255, unique=True)
    roles: list[str] = field(default_factory=list)
```

You provide the value as a `list`. Protean validates that each value in the `list` is of the right type. A `list[datetime]` field holds each element as a UTC-aware `datetime`, with the rule of the [`datetime`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#datetime) field. The same rule covers each item of a `set[datetime]` field and each value of a `dict[str, datetime]` field. In a `list[datetime | None]`, `set[datetime | None]` or `dict[str, datetime | None]` field, it covers each `datetime`, and `None` stays `None`. Some fields skip the rule, such as one that a plain mixin annotates without `field()`. See [`datetime`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#datetime).

```
In [1]: user = User(email="john.doe@gmail.com", roles=['ADMIN', 'EDITOR'])

In [2]: user.to_dict()
Out[2]:
{'email': 'john.doe@gmail.com',
 'roles': ['ADMIN', 'EDITOR'],
 'id': '582d946b-409b-4b15-b3be-6a90284264b3',
 '_version': -1}

In [3]: user2 = User(email="jane.doe@gmail.com", roles=[1, 2])
...
ValidationError: {'roles': ['item 0: Input should be a valid string', 'item 1: Input should be a valid string']}
```

### `None` in a list or dict kept as JSON

SQLite, MySQL and MariaDB keep a list field in a JSON column. PostgreSQL does so for a list with no item type, such as `list[Any] | None`, and for a list whose serializer returns a dict or a list for each item. The default of the field decides what `None` stores:

| Declaration                        | Stored for `None` | `isnull=True`                                           |
| ---------------------------------- | ----------------- | ------------------------------------------------------- |
| With a default, as in \`list[Any]  | None = None\`     | SQL `NULL`                                              |
| With no default, as in \`list[Any] | None = field()\`  | The JSON value `null`, because the column is `NOT NULL` |

On these databases, a dict field such as `dict[str, Any] | None` stores `None` as the JSON value `null`, with or without a default. `isnull=True` does not find the row.

### Items of a list with no item type

A `list[Any]` field takes items that JSON holds: a string, a number, a boolean, `None`, a list or a dict. A `Decimal`, `date`, `datetime`, `UUID` or NaN item raises `ValidationError`. Each item loads with its own type.

### Items with `choices`

On an element that keeps the [default model configuration](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#pydantic-validators-and-settings), an item with `choices` reads the same text as an item without them. The rule covers a list item, a set item and a dict value. The field compares the parsed value with each choice and holds the choice that is equal:

```
# fragment
type Fare = Annotated[Decimal, field(choices=[Decimal("1.50"), Decimal("2.00")])]
type Holiday = Annotated[date, field(choices=[date(2025, 1, 1)])]


class Route(Aggregate):
    fares: list[Fare]
    fares_by_zone: dict[str, Fare]
    holidays: list[Holiday]
```

`Route(fares=["2.0"], fares_by_zone={"north": "1.5"}, holidays=["2025-01-01"])` holds `Decimal("2.00")`, `Decimal("1.50")` and `date(2025, 1, 1)`. Text that does not parse, and text of a value outside the choices, raises `ValidationError` keyed on the field. The exception for a large `int` in [`choices`](https://docs.proteanhq.com/dev/reference/fields/arguments/#choices) applies to items too.

A list of Enum items with `int` values reads text only when the Enum subclasses `int`. When `Priority` is a plain `Enum` with the values 1 and 2, `list[Priority]` accepts `1` and refuses `"1"`. When `Priority` is an `IntEnum`, it accepts both.

On PostgreSQL, a list or set whose item type has `choices` of one value type takes the column of the same item type without `choices`, such as `INTEGER[]` for `int` choices. A `list[X | None]` field takes the column of `list[X]`.

### List of Value Objects

A field annotated `list[Address]` holds a list of `Address` value objects. Each item is an instance. Protean stores the list as a list of dicts:

```
from protean import Aggregate, Domain, Entity, ValueObject
from protean.fields import field

domain = Domain()


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=25, default=None)
    state: str | None = field(max_length=25, default=None)
    country: str | None = field(max_length=25, default=None)


class Customer(Entity, part_of="Order"):
    name: str = field(max_length=50)
    email: str = field(max_length=254)
    addresses: list[Address] = field(default_factory=list)


class Order(Aggregate):
    customer: Customer | None = None
```

```
In [1]: order = Order(
   ...:         customer=Customer(
   ...:             name="John Doe",
   ...:             email="john@doe.com",
   ...:             addresses=[
   ...:                 Address(street="123 Main St", city="Anytown", state="CA", country="USA"),
   ...:                 Address(street="321 Side St", city="Anytown", state="CA", country="USA"),
   ...:             ],
   ...:         )
   ...:     )

In [2]: order.to_dict()
Out[2]:
{'id': '4a9538bf-1eb1-4621-8ced-86bcc4362a51',
 'customer': {'name': 'John Doe',
  'email': 'john@doe.com',
  'addresses': [{'street': '123 Main St',
    'city': 'Anytown',
    'state': 'CA',
    'country': 'USA'},
   {'street': '321 Side St',
    'city': 'Anytown',
    'state': 'CA',
    'country': 'USA'}],
  'id': 'f5c5a750-e9fe-47db-877e-44b7c0ca1dfc'},
 '_version': -1}

In [3]: domain.repository_for(Order).add(order)
Out[3]: <Order: Order object (id: 4a9538bf-1eb1-4621-8ced-86bcc4362a51)>

In [4]: retrieved_order = domain.repository_for(Order).get(order.id)

In [5]: len(retrieved_order.customer.addresses)
Out[5]: 2
```

To change the list, call a list method such as `append()` on the field, or assign a new list to it. Then save the aggregate through its repository. The change is stored only when you save.

```
def add_address(order_id: str, address: Address) -> Order:
    repository = domain.repository_for(Order)
    order = repository.get(order_id)
    order.customer.addresses.append(address)
    repository.add(order)
    return order
```

```
In [6]: add_address(
   ...:     order.id,
   ...:     Address(street="456 Side St", city="Anytown", state="CA", country="USA"),
   ...: )
Out[6]: <Order: Order object (id: 4a9538bf-1eb1-4621-8ced-86bcc4362a51)>

In [7]: len(domain.repository_for(Order).get(order.id).customer.addresses)
Out[7]: 3
```

### In-place changes

On an aggregate, an entity or a projection, an in-place change counts as an assignment to the field. `append()` on a `list` field, `d["key"] = value` on a `dict` field and `add()` on a `set` field are such changes. The change runs the field's rules and marks the element changed, so the next save stores it. On an aggregate, or on an entity that an aggregate holds, it also runs the invariants. A call that leaves the value equal, such as `add()` of an item that the set holds, counts as a change too. The exception is `setdefault()` with a key that the dict holds. A change to a list, dict or set nested inside the field's value counts the same way.

The outer list, dict or set of a process manager field is a plain one. A change to it, such as `append()` on the list, runs no check, so `append()` on a list of value objects accepts a dict. `+=` changes the list and then assigns it to the field. The assignment raises `ValidationError` for a dict, and the list keeps the added dict. The exception is a stored value that breaks a rule of its field, such as a list longer than `max_length`. After a load, that value is read-only, and a change to it raises `IncorrectUsageError`. To change it, assign a new value. A list, dict or set nested where the field's type says `Any` keeps the behaviour of its source:

- **Assigned from a value object, an event, a command or a query:** the nested value stays read-only, and a change to it raises `IncorrectUsageError`.
- **Loaded with the process manager:** Protean rebuilds the fields from the stored event before each later handler run, so the nested value is read-only too. `self.prefs["email"]["daily"] = True` raises in that run.
- **Assigned from an aggregate, an entity or a projection:** the nested value still belongs to that element's field. A change to it runs that element's checks and marks that element changed.

When the source is read-only, each dict nested in a `list[Any]` field stays read-only. In a `list[dict[str, Any]]` field, each dict accepts changes, and a list inside that dict stays read-only. To change the nested values, assign a `copy.deepcopy()` of the value, and change the copy.

On a value object, an event, a command or a query, a list, dict or set field value refuses in-place changes. A list, dict or set nested in lists and dicts inside the value refuses them too. The change raises the `IncorrectUsageError` that assignment to the field raises, and the value stays as it was built. To change a copy, call `list()`, `dict()` or `set()` on the value. A copy made this way keeps nested values read-only, and `copy.deepcopy()` copies every level. A field of an aggregate, an entity or a projection that is assigned such a value holds its own copy of these lists, dicts and sets, and the copy accepts changes.

Two kinds of call still change such a value, because they write its storage directly: a `heapq` function, such as `heapq.heappush(event.tags, "rush")`, and a call through the built-in class, such as `list.append(event.tags, "rush")`. They run no check, so the list can grow past its `max_length`. To use `heapq`, copy the value with `list()` first.

Protean copies the lists, dicts and sets passed to a value object, an event, a command or a query. An element with a longer value takes longer to build.

A shallow copy of an entity that has joined an aggregate runs its invariants on an in-place change. Any other entity that has never joined an aggregate skips them. On an aggregate, an entity or a projection, when a field rule or an invariant refuses the change, the call raises `ValidationError` and the field keeps its value from before the call:

```
# fragment
class Basket(Aggregate):
    items: list[str] = field(max_length=2)


basket = Basket(items=["apple", "pear"])
basket.items.append("plum")  # raises ValidationError, items stays two long
```

The field holds a subclass of `list`, `dict` or `set`, so test it with `isinstance()`. `type(order.tags) is list` returns `False`.

On an event-sourced aggregate, or an entity in its cluster, an in-place change outside an `@apply` method raises `IncorrectUsageError`.

After construction, an in-place change inside an invariant runs the invariants again. An invariant that makes such a change on every run repeats until Python's recursion limit stops it, also when the change leaves the value equal.

A copy of a projection, from `copy.copy(view)` or `view.model_copy()`, has its own changed state, as a [copy of an aggregate or an entity](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#copies) does. A change to the copy does not mark `view` changed, and a save of the copy does not mark `view` saved.

An invariant or a validator can change another field's list, dict or set in place and then refuse the value. The change to the other field stays, and it does not mark the element changed. Write invariants and validators that only read the fields.

A list, dict or set that the field no longer holds, because the field was assigned a new value or the item was removed from the field's value, is a plain value. Protean does not mark the element changed when it changes.

Protean does not track these changes:

- A call through a `heapq` function, such as `heapq.heappush(order.tags, "rush")`, which writes the list's storage directly.
- A call through the built-in class, such as `set.add(order.labels, "rush")`.

To mark the element changed after such a call, assign the field its own value, as in `order.tags = order.tags`. That assignment runs the same checks as any other assignment.

Each in-place call copies the field's whole value and runs its checks. A call that leaves the value equal, such as `add()` of an item the set holds, does so too. A loop of many such calls on a long list takes longer than one assignment of the final list. The exception is `setdefault()`: a call with a key the dict already holds returns the stored value and runs no check.

## Sets

A field annotated `set[T]` holds a Python `set`, as in `tags: set[str] = field(default_factory=set)`. `to_dict()` writes the set as a list. Protean writes each item in its [JSON form](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#json-forms), and then orders the items by the RFC 8785 canonical JSON text of that form. Canonical JSON text has sorted object keys, no whitespace and one fixed spelling for each number. The texts compare as Python strings. The list therefore comes out in the same order in every process, whatever the hash seed. An empty set writes `[]`.

In the table below, the first set is the value of a `set[float | None]` field. The second is the value of a `set[Money]` field, where the value object `Money` has the fields `amount: int` and `currency: str`.

| Set                                                                   | Canonical texts                                                   | `to_dict()`                                                             |
| --------------------------------------------------------------------- | ----------------------------------------------------------------- | ----------------------------------------------------------------------- |
| `{None, 10.0, 9.0, 2.5}`                                              | `null`, `10`, `9`, `2.5`                                          | `[10.0, 2.5, 9.0, None]`                                                |
| `{Money(amount=10, currency="USD"), Money(amount=9, currency="EUR")}` | `{"amount":10,"currency":"USD"}`, `{"amount":9,"currency":"EUR"}` | `[{"amount": 10, "currency": "USD"}, {"amount": 9, "currency": "EUR"}]` |

An Enum member sorts by its value, a `UUID` by its text, and a value object by its `to_dict()` object. On an element that keeps the [default model configuration](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#pydantic-validators-and-settings), the constructor reads the list back as a set when the field reads the JSON form of every item. [JSON forms](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#json-forms) lists the values that a field does not read back. The constructor refuses the `to_dict()` object of a value object, and [`from_dict`](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#from_dict) reads it.

Canonical JSON text has no spelling for NaN or infinity. A `set[float]` field accepts both values, and `to_dict()` then raises `ValueError`. A `list[float]` field writes them unchanged.

A database stores the set as a list, in the column a `list[T]` field takes:

| Database         | Column                                                                                                                                                                                                                                                                   |
| ---------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| PostgreSQL       | `ARRAY` of the item type, or `JSON` when the item's [serializer](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#collections) returns a `dict` or a `list`                                                                                                |
| SQLite and MySQL | `JSON`                                                                                                                                                                                                                                                                   |
| MariaDB          | `LONGTEXT` holding JSON                                                                                                                                                                                                                                                  |
| SQL Server       | `NVARCHAR` holding JSON                                                                                                                                                                                                                                                  |
| Elasticsearch    | `text` with a `wildcard` sub-field named `keyword` for `str`, `uuid.UUID`, `str`-valued Enum or `str` choice items, or the dynamic mapping for other items. See [Field Mapping](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#field-mapping) |

The stored list holds the items in sorted order, whatever order the set was built in. Items that do not compare with each other are sorted by their `repr`. A `-0.0` item is stored as `0.0`, because the two are equal. The field loads the list back as a `set`.

To convert a column that Protean 0.18 created, see the [0.19 migration guide](https://docs.proteanhq.com/dev/guides/migration/v0-19/#time-timedelta-and-set-fields-get-columns-of-their-own-type).

An `exact` filter on the field takes a set, a list or a tuple. An `in` filter takes a list of them, such as `[{"a", "b"}, {"c"}]`. Both ignore the order of the items in each collection and repeated items. Elasticsearch [refuses both lookups](https://docs.proteanhq.com/dev/reference/adapters/database/elasticsearch/#limitations) on a set field.

`update_all()` and `claim()` also take a list or a tuple for a set field. They store its items in the same sorted order, and store equal items once. Each item must have the field's item type, with two exceptions:

- A `time`, `datetime` or `uuid.UUID` item can be given as text.
- An Enum member can be given as its value.

`update_all()` and `claim()` do not convert any other item, such as the text `"2024-01-01"` for a `set[date]` field. The stored list can then hold one value twice or in another order, and an `exact` filter can miss the row.

A JSON column holds each item in its [JSON form](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#json-forms). A `time` or `timedelta` item is therefore stored as ISO 8601 text on SQLite, MySQL, MariaDB and SQL Server, and loads back as a `time` or `timedelta`.

## `dict`

A field annotated `dict[str, T]` holds a dictionary. The example holds free-form JSON, as a dict or a list:

```
from typing import Any

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class UserEvent(Aggregate):
    name: str | None = field(max_length=255, default=None)
    payload: dict[str, Any] | list[Any] = field(default_factory=dict)
```

A regular dictionary can be supplied as value to payload:

```
In [1]: event=UserEvent(
   ...:     name="UserRegistered",
   ...:     payload={'name': 'John Doe', 'email': 'john.doe@example.com'}
   ...: )

In [2]: event.to_dict()
Out[2]:
{'name': 'UserRegistered',
 'payload': {'name': 'John Doe', 'email': 'john.doe@example.com'},
 'id': '44e9143f-f4a6-40da-9128-4b6c013420d4',
 '_version': -1}
```

A `dict[str, Any] | list[Any]` field holds JSON content. Its value is a dict or a list. At any depth, it may contain these values:

- `None`, `bool`, `int`, `str` and a finite `float`
- a list of these values
- a dict with `str` keys and these values

Any other value raises `ValidationError` keyed on the field name. Examples are a `datetime`, a `Decimal`, a set, a tuple, `float("nan")`, a dict that contains itself, an `int` with more digits than `sys.get_int_max_str_digits()` allows (4300 by default), or a key that is not a `str`. Each type must match exactly, so an enum member that subclasses `int` or `str` also raises. The error names the value's path inside the dict and why JSON cannot hold it, such as the value's type. Convert such a value before you assign it, for example with `isoformat()` for a `datetime` or `str()` for a `Decimal`.

```
# fragment
event = UserEvent(name="UserRegistered", payload={"joined_at": datetime.now()})
# ValidationError: {'payload': ["Value at 'joined_at' is of type datetime,
# which is not a JSON type"]}
```

The check runs when you build the object and when you assign the field. On an aggregate, an entity or a projection, it also runs on a change made inside the stored dict or list. `user.payload["at"] = datetime.now()` raises the same `ValidationError` and leaves the dict unchanged.

`field(max_length=1)` refuses a dict with two keys, and a list value with two items. `min_length` sets the fewest keys or items. Each count applies to the top level of the value only.

Four free-form JSON annotations check the content inside the value by the same rule and give the same error messages.

- `dict[str, Any]` holds an object.
- `list[Any]` holds an array. Each item must be JSON content.
- `list[dict[str, Any]]` holds an array of objects. Pydantic refuses an item that is not a dict.
- `dict[str, Any] | list[Any]` holds either. The field refuses a set or a tuple as the whole value.

The `typing` spellings, such as `Dict[str, Any]`, `List[Any]` and `Optional[...]`, get the same check. Each form may add `| None`, and then the field also holds `None`.

The list forms take the whole value as any `list` field does. A tuple, a set, a range or a generator is stored as a list. A set has no fixed order, so sort it before you store it.

The check runs on a bare annotation, an annotation with a default and an annotation with `field()`. It runs on build and on assignment. On an aggregate, an entity or a projection, it also runs on a change inside the stored value.

The check also covers an annotation on a base class that is not a Pydantic model, such as a plain mixin. The annotation may have no value, a plain default or a `field()`. The check skips the annotation when it has no value or a `field()`, a Pydantic model that is not a Protean element already inherits the base class, and the element inherits that model.

When the mixin's annotation has no value and a Pydantic base class, such as another element, has a field of the same name, the element takes the field of the Pydantic base class, with the checks that field has.

A plain value over a field inherited from another Protean element, in the class body or on a plain mixin, replaces only the default. The field keeps the check and its other constraints. A plain mixin can hold a `list`, `dict` or `set`, and each instance gets its own copy. The same value in the class body, such as `tags = ["a"]`, raises `IncorrectUsageError`. Declare the field on the subclass with a default factory, as in `tags: list[str] = field(default_factory=lambda: ["a"])`.

```
# fragment
class Order(Aggregate):
    meta: dict[str, Any] = field(default_factory=dict)


Order(meta={"placed": datetime.now()})
# ValidationError: {'meta': ["Value at 'placed' is of type datetime,
# which is not a JSON type"]}
```

### Dict of Value Objects

A field annotated `dict[str, Address]` holds a string-keyed `code → value object` map. Each value is a `ValueObject` instance that Protean reconstructs and validates on load. For storage, Protean serializes each value to a plain dict (a single JSON column), as it does for a [list of value objects](#list-of-value-objects):

```
from protean.fields import field


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=25, default=None)


class Customer(Aggregate):
    name: str | None = field(max_length=50, default=None)
    # {"home": Address(...), ...}
    addresses: dict[str, Address] = field(default_factory=dict)
```

The values must be value objects. A dict value raises `ValidationError` in the constructor and on assignment. `from_dict` builds each dict value as a value object. For JSON of primitives with no fixed structure, use `dict[str, Any]` instead. When you model a small, embedded `code → concept` map, use a `dict` of value objects (see the [reference-data pattern](https://docs.proteanhq.com/dev/patterns/model-reference-data/index.md)).
