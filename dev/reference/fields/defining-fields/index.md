# Defining fields

Applies to: DDD · CQRS · Event Sourcing

You declare a field with a type annotation. `field()` sets its rules and its default. [`auto()`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#auto) declares a value that Protean generates, and `auto(identifier=True)` makes that value the identifier. [`timestamp()`](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#timestamp) declares a time that Protean records.

The field name `element_type` is reserved, because Protean stores the element's kind in the class attribute of that name. An aggregate, entity, value object, command, event, query, projection or process manager that declares a field named `element_type` raises `IncorrectUsageError` when Python creates the class. So does `class Memo(LabelMixin, Aggregate)` when `LabelMixin` declares the field. The message names the field and the class.

## Annotations and `field()`

A field states its type as a plain Python annotation:

```
from datetime import date

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class Customer(Aggregate):
    name: str = field()
    born_on: date
    nickname: str | None = None
    loyalty_points: int = 0
    tags: list[str] = field(default_factory=list)
```

Documentation generators, schema exporters, and IDE inspectors can discover fields declared this way.

A bare annotation of `str`, `int`, `float`, `bool`, `Decimal`, `date` or `datetime` builds a field. So does a `list` or `set` of one of these types, or a `dict` with `str` keys and values of one of these types. `born_on: date` declares the same field as `born_on: date = field()`. A bare `int` or `float` field refuses `True` and `False`.

A bare annotation of `time`, `timedelta` or `bytes`, alone or in one of these collections, also builds a field. The `time` field [refuses a UTC offset](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#time-and-timedelta). The `timedelta` field [refuses text with two readings](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#text-for-a-timedelta-field). The `bytes` field [reads base64 text](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#base64-text-for-bytes).

A bare `str` field has no `max_length`, so it accepts text of any length.

A `str` field that a database key covers needs a `max_length`. MySQL and SQL Server refuse a key over a whole string column that has no length, and MySQL counts four bytes for each character. Registration raises `IncorrectUsageError` for a `str` field with `unique=True` or `identifier=True` and no `max_length`, on a concrete aggregate, entity or projection. `Domain.init()` raises it for a `str` field with no `max_length` that an `Index` on such an element lists in `fields`, including a field that a plain mixin annotates. For a mixin field, declare the field on the element with `field(max_length=...)`. Declare the length with the rule:

```
# fragment
class Product(Aggregate):
    sku: str = field(identifier=True, max_length=13)
    slug: str = field(unique=True, max_length=80)
```

The rule covers fields declared with a `str` annotation, with or without `field()` or `auto()`, and a `str` field with `choices`. The rule skips abstract elements, commands and events. The identifier of a cache-backed projection needs no `max_length` unless it sets `unique=True` or an `Index` lists it in `fields`. An `auto()` identifier annotated `str` on the `uuid` strategy needs no `max_length`. A column in the `include` of an `Index` needs none either. `Domain.init()` checks each field again, after every alias and setting is in place.

Protean stores a UUID it generates as text in a `VARCHAR(36)` column, so a value over 36 characters for that identifier raises `ValidationError`. On the `uuid` strategy, this applies to each identifier below when it has no `max_length`:

- the added `id`, on the `string` identity type
- an `auto()` identifier annotated `str`, on the `string` or `uuid` identity type

A value that Protean loads from a database, a cache or a snapshot skips this check. So does an identifier that an `@apply` handler sets on its own aggregate or on a child of that aggregate. The constructor of a cache-backed projection runs the check too.

On the `function` strategy with the `string` identity type, your identity function sets the length of each value. A concrete aggregate, entity or database-backed projection cannot rely on the added `id` there, and `Domain.init()` raises `ConfigurationError`. Declare the identifier with the longest length your function returns: `id: str = field(identifier=True, max_length=N, default_factory=...)`.

`field()` sets the rules of a type, such as `max_length`, `min_value` and `choices`:

```
from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


class LineItem(Entity, part_of="Order"):
    description: str = field(max_length=200)
    quantity: int = field(min_value=1, default=1)
    unit_price: float | None = field(min_value=0, default=None)


class Order(Aggregate):
    customer_name: str = field(max_length=100)
    items: list["LineItem"] = field(default_factory=list)
```

A field declared with a bare annotation or `field()` is required unless it has a default or sets [`init=False`](https://docs.proteanhq.com/dev/reference/fields/arguments/#init):

- `name: str = field()` and `born_on: date` are required.
- `nickname: str | None = None` is optional, and its value is `None` when the caller passes none.
- `loyalty_points: int = 0` takes `0` when the caller passes none.
- `notes: str | None = field()` is required, and it accepts `None` as its value. A SQL database stores a required field in a `NOT NULL` column, so saving `None` in `notes` fails there. Declare `notes: str | None = None` to store `None`. Three kinds of field store `None` there. A value object field such as `address: Address | None` gets nullable columns. On SQLite, PostgreSQL, MySQL and MariaDB, a list [kept in a JSON column](https://docs.proteanhq.com/dev/reference/fields/container-fields/#none-in-a-json-list), such as `tags: list[Any] | None = field()`, stores the JSON value `null`. So does a dict field such as `settings: dict[str, Any] | None = field()`. SQL Server binds SQL `NULL` for both, so saving `None` in a required list or dict fails there.

A field declared by its annotation refuses an empty value:

- A `str` field with no `| None` refuses `""`, with or without a default. `notes: str | None` accepts `""`.
- Each item of a `list[str]` or `set[str]` refuses `""`. `list[str | None]` accepts `""` as an item.
- A `list`, `set` or `dict` field with no default refuses `[]`, `set()` or `{}`. `tags: list[str] | None = None` has a default, so it accepts `[]`.

The same rules cover an annotation on a plain mixin when the annotation has no value, a plain default or a `field()`. A plain mixin is a base class that is neither a Protean element nor a Pydantic model. A mixin with `body: str` gives `class Note(BodyMixin, Aggregate)` a `body` that refuses `""`. To accept an empty value, declare the field with `field(min_length=0)`, on the mixin or on the element class. For a `str` field, `| None` also accepts `""`.

A plain mixin may declare a field with `field()`, `auto()` or `timestamp()`. An element class that subclasses its element base, as in `class Memo(NoteMixin, Aggregate)`, takes that field as if it declared the field itself:

- The options and the default apply on the element class. With `note: str = field(default="hi", max_length=5)` on `NoteMixin`, `Memo` has a `note` that defaults to `"hi"` and refuses a value longer than 5 characters.
- An annotation of `note` on the element class replaces the mixin's declaration, with or without `field()`.
- When another plain mixin annotates `note`, or a base element declares a `note` field, the element class takes the declaration that comes first in its method resolution order (`Memo.__mro__`).
- A plain value with no annotation, such as `note = "yo"` on the element class, replaces the default of a `field()` or an `auto()`. The other options stay. With Pydantic 2.13 or earlier, `None`, a `datetime` or an instance of a [converted class](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#converter-and-serializer) in the body of the element class raises `PydanticUserError`. Annotate the field there, as in `note: str | None = None`. A converted field also needs its `converter` and `serializer` again.
- A plain value with no annotation raises `IncorrectUsageError` when the mixin declares the field with `timestamp()` or as an identifier. Protean fills a `timestamp()` field from the domain clock, and an identifier takes no default.
- A method with the field's name, on the element class or on a class before the mixin in the method resolution order, raises `IncorrectUsageError` when Python creates the element class.

The element class does not take the default or the options of a mixin's `field()` in these cases:

- The mixin's `field()` has no annotation, as in `note = field(default="hi")`. The element class then has no `note` field.
- A Pydantic model that is not a Protean element already inherits the mixin, and the element class inherits that model.
- The element class, or a base class listed before the mixin, has a property with the same name. Creating the element without `note` then raises `ValidationError`.

A plain mixin can give a field a default with no `field()`, as in `note: str = "hi"`. When the element class declares `note` again, its own default applies, as in `note: str | None = None`. With `note: str = field()` the field is required. A bare `note: str` sets no default, so the field keeps `"hi"`.

Do not apply `@dataclass` to a mixin that holds a `field()`. A dataclass treats the field as one with no default. Python raises `TypeError` when a field with a default comes before it.

A mixin with no `field()` can come before a base element that has a field with the same name, as in `class Memo(BodyMixin, Note)`. When `body` is a `str` on both, `Memo` refuses `""`, even when `Note` declares `min_length=0` or the choice `""`. When neither the mixin nor `Memo` gives `body` a value, the field keeps the type, the default and the other constraints that `Note` declares. When `Note` declares `max_length=0`, creating `Memo` raises `IncorrectUsageError`.

The rules skip a mixin field in these cases:

- The element class, or a base class listed before the mixin, declares a field with the same name.
- The field is the `id` of an aggregate, an entity or a projection, and the mixin's annotation has no value or a plain default. An `id` that the mixin declares with `field(identifier=True)` refuses `""`.
- A Pydantic model that is not a Protean element already inherits the mixin, and the element class inherits that model.

Two declarations lift the rule for a field whose empty value is valid:

- `caption: str = field(min_length=0)` accepts `""`, and `slots: list[str] = field(min_length=0)` accepts `[]`. The items of `slots` still refuse `""`.
- `tags: list[str] = field(default_factory=list)` accepts `[]`.

`addresses: list[Address] = field(default_factory=list)` declares a list of value objects that accepts `[]`. `items: list[OrderItem]` declares a list of child entities. See [Child entity annotations](https://docs.proteanhq.com/dev/reference/fields/association-fields/#child-entity-annotations).

When an empty value is shorter than the default minimum length of 1, the error message names the fix:

- **An empty field value:** the message says to set `min_length=0` on the field.
- **An empty item of a list or set:** the message says to set `min_length=0` in a shared type for the items.

The message leaves out the fix in these cases:

- The field is an identifier.
- The `field()` of the value sets `min_length`. For an item, this is the `field()` in the shared type. The `min_length` of the list or set counts items, so it does not change the error of an item.
- An [`error_messages`](https://docs.proteanhq.com/dev/reference/fields/arguments/#error_messages) text for the failed check replaces the whole message.
- The `field()` of the value sets `choices`. The message then lists the choices.

An error that Pydantic reports on a list or set item names the item at the start of its message. A list item is named by its position, as in `item 1: String should have at least 1 character`. A set item is named by its value, as in `item '': String should have at least 1 character`. A dict value is named by the `repr` of its key, as in `item 'home': String should have at least 1 character`. An error on a `dict` key names no item. A field validator's error, such as the boolean check on a `list[int]`, sits on the whole field and names no item.

A `str` field with no `| None` and the default `""` raises `IncorrectUsageError` when Protean creates the class. Declare it as `nick: str = field(default="", min_length=0)`. A `str` field with no `| None` and no `min_length` raises the same error when it declares `max_length=0` or the choice `""`. A `list`, `set` or `dict` field with no default and no `min_length` raises it when it declares `max_length=0`.

`field()` takes two keyword arguments for the default:

| Argument          | Meaning                                                                                        |
| ----------------- | ---------------------------------------------------------------------------------------------- |
| `default`         | The field's value when the caller passes none. Protean never calls it.                         |
| `default_factory` | A function of no arguments. Each instance that gets no value gets the function's return value. |

A field takes at most one of the two arguments. Passing both raises `IncorrectUsageError`. `tags: list[str] = field(default_factory=list)` gives each `Customer` its own list.

`field()` also takes rule keywords, such as `max_length`, `greater_than` and `pattern`. Each keyword fits some annotated types. See [Rule keywords on `field()`](https://docs.proteanhq.com/dev/reference/fields/arguments/#rule-keywords-on-field) for the keywords and the types each one fits.

Protean raises `IncorrectUsageError` when `field()` sits on:

- a name with no annotation,
- a `ClassVar` or an `Annotated[...]` annotation,
- an aggregate class, alone or in a `list`, `dict`, `tuple` or `set`,
- an entity class on any element other than an aggregate or entity,
- an entity class on an aggregate or entity in a form other than `list[Child]`, `Child` or `Child | None` in the field's own annotation, such as a shared type,
- a name that starts with `_`.

On an aggregate or entity, `field()` on `list[Child]`, `Child` or `Child | None` declares a child entity field. See [Child entity annotations](https://docs.proteanhq.com/dev/reference/fields/association-fields/#child-entity-annotations).

Protean also raises `IncorrectUsageError` for `field(default=None)` on an annotation that does not accept `None`, such as `str`. Annotate the field as `str | None`.

Protean checks each default when it creates the class, and raises `IncorrectUsageError` when the default is:

- a `list`, `dict` or `set`. Declare `field(default_factory=list)` instead.
- a function or a class. Pass it as `field(default_factory=...)`.
- a value the field rejects, such as `quantity: int = "one"`.

The same check covers a plain default such as `tags: list[str] = []`. A default whose annotation holds a string that does not evaluate, such as a class declared later in the module, gets no type check at class creation. Neither does the default of a field that a `before`, `wrap` or `plain` field validator receives, because the validator can convert it. [Timing of the default checks](https://docs.proteanhq.com/dev/concepts/internals/field-system/#timing-of-the-default-checks) lists when each one raises.

`field(default_factory=...)` raises `IncorrectUsageError` when the function has a positional or keyword parameter with no default. A function that takes only `*args` or `**kwargs` passes. Protean never calls the factory at class creation. It validates the factory's return value when it builds an instance.

### Plain values over inherited fields

A plain value with no annotation, such as `label = "x"`, over a field inherited from another Protean element replaces only the default. The field keeps its other options. The value can come from the class body, from a plain mixin or from another element class that the class lists as a base. With `label: str = field(max_length=3)` on `Base`, a subclass that sets `label = "x"` still refuses `Child(label="abcdef")`.

Protean raises `IncorrectUsageError` for these values:

- a value that the field rejects, such as `label = "abcdef"`
- a function or a class with the name of the field
- a `list`, `dict` or `set` in the class body. A plain mixin can hold one, and each instance gets its own copy
- a Pydantic `Field(...)` on a plain mixin
- any value over an inherited `timestamp()` field
- any value other than `...` over an inherited identifier declared with `field()` or `auto()`
- on an aggregate or an entity, any value over an inherited field that holds a child entity or links to another element

The error comes when Protean creates the class. For a child entity class that is not defined at that point, a value such as `None` raises at `domain.init()`. When the field's annotation holds another name that does not resolve yet, [Timing of the default checks](https://docs.proteanhq.com/dev/concepts/internals/field-system/#timing-of-the-default-checks) lists when a refused value raises. On a field with a `before`, `wrap` or `plain` Pydantic validator, a rejected value raises `ValidationError` when an instance takes the default.

A mixin listed after a base also replaces the default. With `class Shop(ShortLabels, Base)` and `class Branch(Shop, LongLabels)`, `Branch` takes the value of `LongLabels`.

To change another option, declare the field on the subclass with its annotation, as in `label: str = field(default="abcdef", max_length=6)`.

## Shared field types

A `type` statement declares a field type that several fields share. Its value is `Annotated[T, field(...)]`, where `T` is a type that `field()` takes. The highlighted lines declare three shared types:

```
from typing import Annotated

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


def is_company_address(value: str) -> None:
    if not value.endswith("@acme.com"):
        raise ValueError("Use an acme.com address")


type OrderId = Annotated[str, field(max_length=12)]
type Email = Annotated[str, field(max_length=254)]
type WorkEmail = Annotated[Email, field(validators=[is_company_address])]


class Order(Aggregate):
    order_id: OrderId = field(identifier=True)
    buyer_email: Email
    approver_email: WorkEmail | None = None
    cc: list[Email] = field(default_factory=list)
```

Protean replaces the shared type with its value when it creates the class. `buyer_email: Email` declares the same field as `buyer_email: str = field(max_length=254)`. The field's `FieldSpec` in `__protean_field_meta__` holds the shared type's name in `shared_type`. A collection field holds its item's shared type name in `content_shared_type`. A `type` statement with no `field()`, such as `type CustomerId = str`, declares the plain type.

A SQL column and an Elasticsearch mapping follow the value of the `type` statement, so a `type Moment = datetime` field gets a datetime column. A value object gets one column for each of its fields.

A field can use a shared type in these positions:

- alone, as in `buyer_email: Email`,
- with `| None`, as in `approver_email: WorkEmail | None = None`,
- as the item of a `list` or `set`, as in `cc: list[Email]`,
- as the value of a `dict` with `str` keys, as in `contacts: dict[str, Email]`.

A shared type in any other position, such as `list[Email | None]`, raises `IncorrectUsageError`.

A plain mixin that uses a shared type gives the field its own `field()`. With no `field()`, as in `buyer_email: Email` on the mixin, Protean raises `IncorrectUsageError`. The error comes when Python creates the element class, or at `domain.init()` when the `type` statement comes after that class.

Declare a shared type that has a `field()` before each class that uses it. Under `from __future__ import annotations`, Python also accepts one declared after the class. Protean then raises `IncorrectUsageError` at the first instance or at `domain.init()`, whichever comes first.

A module can declare a shared type with no `field()`, such as `type CustomerId = str`, after an element class that annotates a field with it. `domain.init()` replaces the shared type with its value and builds the same `FieldSpec` as for one declared before the class. Create instances after `domain.init()`. An instance created earlier skips the field's checks: a `type Quantity = int` field accepts `True`, and a `type Opens = time` field accepts a value with a UTC offset.

An element class can inherit a field from a Pydantic model that is not a Protean element. Declare the field's shared type before that model. When the shared type comes after the model, `domain.init()` raises `IncorrectUsageError`.

A collection item takes the options of its shared type. The collection field takes the options of its own `field()`, so `field(default_factory=list)` on `cc` gives each order its own list.

### Quoted names in a shared type

The value of a `type` statement can quote a class name, as in `type Places = list["Address"]`. A quoted name has one meaning. When the module of the `type` statement binds `Address` to one class, and the element that uses `Places` finds another class named `Address`, Protean raises `IncorrectUsageError`. The message names both classes with their modules.

Protean looks for the other class in these places:

- the body of the element class,
- the module of the element class,
- the function that defines the element class, when that class and the `type` statement are in different modules,
- the body and the module of the plain mixin that declares the field, when a mixin does,
- the registered elements, when none of the other places binds the name.

An element that inherits the field counts too, with its own body, function and module, while the field still quotes the name at `domain.init()`. An element or a base class between it and the class that declares the field also counts when it gave the field its class.

The rule also covers the return annotation of a `@computed` method. Protean searches the body and the module of the class that holds the method, the function that defines that class, then the registered elements. When a plain mixin holds the method, the function that defines the element counts instead. A function in the module of the `type` statement does not count.

For a field, the class statement raises the error when two conditions hold by then: the module of the `type` statement binds the name, and the body or module of the element or the mixin binds it to another class. For a `@computed` method, the second condition reads only the body and module of the class that holds the method. `domain.init()` raises the error in every other case. It also raises the error for an inherited field, and for a `type` statement that the module imports after the class.

Rename one of the two classes. After a rename, import the class that the `type` statement quotes into the module that uses `Places`, unless the domain registers that class. An `Enum` or a dataclass always needs the import.

When the module that uses `Places` imports its own `Address` from a package, you can instead import that class under another name, and import the `Address` of the `type` statement beside it:

```
# fragment
from sdk import Address as SdkAddress
from shared import Address, Places
```

The field then holds the `Address` of `shared`, whichever of the two classes the domain registers.

Protean reports no clash in these cases:

- The `type` statement, the element and the mixin are in one module.
- The module of the `type` statement binds the name to something other than a class.
- None of the places in the list above binds the name to a class.
- The `type` statement is in the body of a class or a function. Protean cannot tell which class the quoted name means there.
- The two classes have the same module and the same qualified name, as when one function creates both.
- The module of the `type` statement does not bind the name at run time, as when it imports the name under `if TYPE_CHECKING:`.

Two registered value objects named `Address` raise `ConfigurationError` at `domain.init()` when the element finds the name in none of the other places.

### Combining options

The field's own `field()` adds to the options of its shared type. `order_id: OrderId = field(identifier=True)` declares an identifier with a `max_length` of 12. A plain default, as in `approver_email: WorkEmail | None = None`, sets the field's default.

Each option takes its value from one place, with two exceptions:

| Option           | When the shared type and the field both set it                                                          |
| ---------------- | ------------------------------------------------------------------------------------------------------- |
| `validators`     | The field runs the shared type's validators, then its own.                                              |
| `error_messages` | The field's text for a key replaces the shared type's text. The other keys keep the shared type's text. |
| any other option | Protean raises `IncorrectUsageError`.                                                                   |

A shared type can be built from another shared type, as `WorkEmail` is built from `Email`. The same rules combine the inner type's options with the outer type's options. The inner type's validators run first. For an `error_messages` key that both types set, the outer type's text wins. Two shared types that both set `max_length` raise `IncorrectUsageError`. A shared type built from itself also raises `IncorrectUsageError`.

### Options a shared type cannot set

These options describe one field, so only the field's own `field()` sets them: `identifier`, `unique`, `transitions`, `frozen`, `init`, `renamed_from`, `deprecated`, `default`, `default_factory` and `via`. A shared type whose `field()` passes one of them raises `IncorrectUsageError`, also when it passes the option's default value, as in `field(init=True)`. The message names the field, the shared type and the option. A shared type holds at most one `field()` call.

### `field()` inside `Annotated` on a field

`field()` declares a shared type only inside a `type` statement. A field annotated `Annotated[str, field(max_length=8)]` raises `IncorrectUsageError`. So does an alias assigned with `=`, such as `OrderId = Annotated[str, field(max_length=8)]`, and a `field()` call inside the item of a collection. The message gives the two forms to write: the plain type with `= field(...)` after it, or a `type` statement.

A generic `type` statement, such as `type Many[T] = list[T]`, is not a shared type. Protean refuses it as it refuses any other annotation outside the [legal field types](#legal-field-types).

## Legal field types

Protean checks the type annotation of each field when it creates the class. A field's type is one of these:

- a scalar type: `str`, `int`, `float`, `bool`, `Decimal`, `date`, `datetime`, `time`, `timedelta`, `bytes` or `UUID`,
- an Enum whose member values are all `str` or all `int`,
- a value object class,
- an entity class,
- a plain class, with both `converter` and `serializer` in its `field()`. See [Converter and serializer](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#converter-and-serializer),
- `list[T]`, `set[T]` or `dict[str, T]`, with an item type that follows the item rules below,
- a shared type, in the positions that [Shared field types](#shared-field-types) lists,
- a free-form JSON form: `dict[str, Any]`, `list[Any]`, `list[dict[str, Any]]` or `dict[str, Any] | list[Any]`.

Each of these types is also legal as `T | None`. `Optional[int]` reads as `int | None`, and `typing.List[int]` reads as `list[int]`. A scalar type matches exactly, so a subclass of `str` that is not an Enum is a plain class. A plain class is a class that is not in this list and that no other row in the table of refused annotations below covers. Other rows cover a Pydantic type, an aggregate class, a `TypedDict`, a `Protocol` without `@runtime_checkable`, and an Enum outside this list, so Protean refuses each of them with both options too.

A free-form JSON field holds any JSON value:

```
class Product(Aggregate):
    name: str = field(max_length=50)
    price: float | None = field(min_value=0, default=None)
    stock: int = field(default=0)
    metadata: dict[str, Any] = field(default_factory=dict)
```

The items of a collection follow these rules:

- A `list` or a `set` holds a scalar type, an Enum, a value object or a converted class.
- A converted class is a plain class in a shared type that sets `converter` and `serializer`. It is an item or a `dict` value only through that shared type.
- A `list` also holds a child entity, as in `items: list[LineItem]`.
- A `dict` has `str` keys. Its values are a scalar type, an Enum, a value object or a converted class.
- A scalar, Enum or value object item may be `| None`, as in `list[str | None]`.
- A child entity item is never `| None`.
- A collection never holds a collection. `list[dict[str, Any]]` is the one exception.

Protean raises `IncorrectUsageError` for any other annotation. The message names the class, the field and the form to write:

| Annotation                                                                                                                                                         | Write instead                                                                                                                                                       |
| ------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `dict`                                                                                                                                                             | `dict[str, T]`, or `dict[str, Any]` for free-form JSON                                                                                                              |
| `list`                                                                                                                                                             | `list[T]`, or `list[Any]` for free-form JSON                                                                                                                        |
| `Any`                                                                                                                                                              | a type from the legal list, or \`dict[str, Any]                                                                                                                     |
| `frozenset[T]`                                                                                                                                                     | `set[T]`                                                                                                                                                            |
| `tuple[...]`                                                                                                                                                       | `list[T]`, or a value object for a fixed set of parts                                                                                                               |
| a union of two types, such as \`int                                                                                                                                | str\`                                                                                                                                                               |
| `Literal[...]`                                                                                                                                                     | the value type, with the values in `field(choices=[...])`                                                                                                           |
| a Pydantic type, such as `EmailStr` or `HttpUrl`                                                                                                                   | `str`                                                                                                                                                               |
| an aggregate class                                                                                                                                                 | a field that holds the aggregate's identifier, or a value object on a command, event, value object, projection or query                                             |
| a `TypedDict`, or a `Protocol` without `@runtime_checkable`                                                                                                        | a value object                                                                                                                                                      |
| `NewType("Sku", str)`                                                                                                                                              | the base type, `str`                                                                                                                                                |
| a plain class                                                                                                                                                      | a value object, or the class with [`field(converter=..., serializer=...)`](https://docs.proteanhq.com/dev/reference/fields/custom-fields/#converter-and-serializer) |
| a generic `type` statement alias, such as `type Many[T] = list[T]`                                                                                                 | the alias's value, written on the field                                                                                                                             |
| a shared type in another position, such as \`list\[Email                                                                                                           | None\]\`                                                                                                                                                            |
| `Annotated[T, ...]` on a legal type `T`, with any metadata such as a Pydantic `Field(...)`, a constrained type such as `conint(gt=0)`, or a `= Field(...)` default | the plain type with `field(...)`                                                                                                                                    |
| a collection inside a collection                                                                                                                                   | a value object                                                                                                                                                      |
| `dict[int, T]`                                                                                                                                                     | `dict[str, T]`                                                                                                                                                      |
| `set[LineItem]` or `dict[str, LineItem]` with a child entity `LineItem`                                                                                            | `list[LineItem]`                                                                                                                                                    |
| \`list\[LineItem                                                                                                                                                   | None\]`with a child entity`LineItem\`                                                                                                                               |
| `Annotated[Money, ...]` with a value object `Money`                                                                                                                | `Money` with `field(...)`                                                                                                                                           |
| `Annotated[LineItem, ...]` with a child entity `LineItem`                                                                                                          | `LineItem` with `field(...)`                                                                                                                                        |
| `list[int, str]`, `set[int, str]` or `dict[str]`                                                                                                                   | `list[T]`, `set[T]` or `dict[str, T]`                                                                                                                               |
| `None`                                                                                                                                                             | the type of the value, with \`                                                                                                                                      |
| `Final[T]` or `InitVar[T]`                                                                                                                                         | `T`                                                                                                                                                                 |
| `Self` or another `typing` special form                                                                                                                            | the type the field holds                                                                                                                                            |
| an Enum with no members, or whose values are not all `str` or all `int`, such as `float` values or a mix of `str` and `int`                                        | an Enum whose values are all `str` or all `int`                                                                                                                     |

The element that declares the field decides what an entity class or an aggregate class does:

| Element                                         | Entity class                                                                                                                  | Aggregate class                          |
| ----------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------- |
| Aggregate, entity                               | Declares a [child entity field](https://docs.proteanhq.com/dev/reference/fields/association-fields/#child-entity-annotations) | Refused. Hold the aggregate's identifier |
| Process manager                                 | Refused. Use a value object                                                                                                   | Refused. Hold the aggregate's identifier |
| Command, event, value object, projection, query | Refused. Use a value object                                                                                                   | Refused. Use a value object              |

The check finds the class inside a union, a type argument such as `list[Item]`, an `Annotated[...]` and a type alias. It also reads the value of a `type` statement, such as `type Buyers = list["Customer"]`, with the name quoted or not. A [quoted name](https://docs.proteanhq.com/dev/reference/fields/container-fields/#annotation-form) in a field's own type raises once it resolves, when the class statement runs or at `domain.init()`.

The class statement also checks the annotation beside a `FieldSpec(...)`, and the value of a `type` statement in that annotation. It finds a class declared before the element. A quoted name passes there in these places:

- beside another name that does not resolve, in the same annotation or `type` statement value,
- inside a `NewType`,
- in the argument list of a `Callable`.

Protean checks the annotations a class declares. It also checks the annotations of a base class that is not a Pydantic model, such as a mixin, and the message then names the mixin. For a field that the mixin declares with `field()`, the message names the element class. The check skips a name that starts with `_`, a `ClassVar`, and a string annotation that names a class Protean cannot find yet. `domain.init()` checks that annotation once it resolves the name. It also skips the `id` field that Protean adds, and the classes that Protean builds itself, such as a fact event.

## Enum and UUID fields

An Enum field holds the Enum member, and a `uuid.UUID` field holds a `UUID` object. Pydantic converts a raw value when it builds an instance:

```
import uuid
from enum import Enum

from protean import Aggregate, Domain

domain = Domain()


class ShipmentStatus(Enum):
    PACKED = "packed"
    SHIPPED = "shipped"


class Priority(Enum):
    LOW = 1
    HIGH = 2


class Shipment(Aggregate):
    status: ShipmentStatus | None = None
    priority: Priority | None = None
    tracking_ref: uuid.UUID | None = None
```

```
# fragment
shipment = Shipment(
    status="packed",
    priority=2,
    tracking_ref="6f1c1f3e-2b4a-4c55-9a0e-3d2b7f9c8e10",
)
shipment.status              # ShipmentStatus.PACKED
shipment.priority            # Priority.HIGH
type(shipment.tracking_ref)  # <class 'uuid.UUID'>
```

A value outside the Enum, or a string that is not a UUID, raises `ValidationError`.

`to_dict()` writes the member's value and the UUID as lowercase hyphenated text, so `json.dumps()` accepts the result. A list or a dict writes each item the same way.

Each database adapter stores the member's value and the UUID, and loads them back as the member and a `UUID` object:

| Field                              | SQL column                  | Elasticsearch mapping |
| ---------------------------------- | --------------------------- | --------------------- |
| An Enum whose values are all `str` | the column of a `str` field | `keyword`             |
| An Enum whose values are all `int` | `INTEGER`                   | `integer`             |
| A `uuid.UUID` field                | UUID                        | `keyword`             |

A UUID column holds 32 hex digits in `CHAR(32)` on SQLite, MySQL and MariaDB. It is `UUID` on PostgreSQL and `UNIQUEIDENTIFIER` on SQL Server. The memory adapter and Elasticsearch hold the lowercase hyphenated text. On PostgreSQL, a `list[E]` field with an Enum `E` stores an array of the member values' type. A `list[uuid.UUID]` field stores a `VARCHAR` array.

A filter takes the member, the UUID or the stored value. `filter(priority=Priority.HIGH)` and `filter(priority=2)` match the same rows. Protean rewrites UUID text in its lowercase hyphenated form, so `filter(tracking_ref=ref)` and `filter(tracking_ref=str(ref).upper())` match the same rows. A field inside a `Q` object follows the same rules.

A filter compares stored values. A member of another Enum with the same value matches the same rows. A text lookup, such as `startswith` or `icontains`, on a `uuid.UUID` field that is not an identifier raises `NotImplementedError`.

On MySQL, MariaDB and SQL Server, an Enum field with `str` values has a column with no length. Such a column cannot be unique or part of an `Index`, and an Enum field takes no `max_length`. To index the field, annotate it with `str` and list the values in `field(choices=[...], max_length=...)`.

## Computed fields

`@computed` declares a field whose value a method computes:

```
from decimal import Decimal

from protean import Aggregate, Domain, Entity
from protean.fields import computed, field

domain = Domain(name="Store")


class OrderItem(Entity, part_of="Order"):
    price: Decimal
    quantity: int


class Order(Aggregate):
    customer: str = field(max_length=100)
    items: list[OrderItem] = field(default_factory=list)

    @computed
    def total(self) -> Decimal:
        return sum((item.price * item.quantity for item in self.items), Decimal(0))
```

An aggregate, entity, value object, projection, command, query or process manager can declare one. `fields()` lists the field with `computed` set to `True` and `required` set to `False`. `attributes()` lists it the same way. When the method returns a value object, `attributes()` lists one column for each field of the value object instead.

| Operation                                         | Behaviour                                                                                                                            |
| ------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------ |
| Read `order.total`                                | Runs the method. Protean keeps no copy of the result.                                                                                |
| `Order(total=...)`                                | Raises `ValidationError` keyed on the field name.                                                                                    |
| `price.replace(total=...)` on a value object      | Raises `ValidationError` keyed on the field name.                                                                                    |
| `order.total = ...`                               | Raises `InvalidOperationError`.                                                                                                      |
| `to_dict()` and a message payload                 | Include the value.                                                                                                                   |
| Pydantic's `model_dump()` and `model_dump_json()` | Leave out the value.                                                                                                                 |
| `from_dict()`                                     | Refuses the key. In [rebuild mode](https://docs.proteanhq.com/dev/reference/domain-elements/object-model/#rebuild-mode), ignores it. |
| Save                                              | Writes the value to a nullable column of the return type. A value object return type gets one column for each of its fields.         |
| Load                                              | Ignores the stored value.                                                                                                            |
| Query                                             | Filters and sorts on the stored value.                                                                                               |
| Fact event                                        | Holds the value at the save, in a plain field of the return type.                                                                    |
| Equality of value objects                         | Compares the other fields only.                                                                                                      |

These changes leave an old computed value in the database until the next save that writes the row. A query can match the old value until then, and a load still computes the new one:

- `update_all()` and `claim()` write the values you pass. They do not compute the field again.
- An edit to the method's code updates no stored row.
- A save writes the row of a child entity only when a field of that child changes. A change to its parent or to an entity below it does not count.
- SQLite, MySQL, MariaDB and SQL Server store a `list`, `set` or `dict` of value objects as JSON that includes their computed values. After an edit to the method's code, an `exact` or `in` filter on the collection misses the rows saved before the edit.

The method takes `self` alone and has a return annotation, which is a [legal field type](#legal-field-types). Protean does not convert the returned value to that type. `sum()` over no items returns the `int` `0`, so pass a start value, as in `sum(prices, Decimal(0))`. A fact event holds each returned `datetime` in UTC and reads a naive one as UTC. The aggregate or entity keeps it as returned.

MySQL, MariaDB and SQL Server refuse a `Decimal` column with no `precision` and `scale`. On these databases, return a [shared type](#shared-field-types) that sets both: `type Amount = Annotated[Decimal, field(precision=19, scale=4)]`.

A shared return type can carry rules, such as `choices`. Protean checks the returned value against them only when it builds a [fact event](https://docs.proteanhq.com/dev/guides/domain-definition/events/#fact-events). A save of an aggregate without fact events stores the value unchecked.

A save of an aggregate with fact events raises `ValidationError` when the method returns a `datetime` outside the supported range in UTC. A returned set of `datetime` items is counted against the `min_length` of its type after equal instants count as one.

Protean raises `IncorrectUsageError` when Python creates a class with one of these methods:

- a method with no return annotation, or one annotated `-> None`
- a method with a return annotation that is not a legal field type
- a method with no `self`, or with a parameter other than `self`
- a method declared with `async def`, or one that uses `yield`
- a method that also has `@property`, `@cached_property`, `@classmethod` or `@staticmethod`
- a method whose name starts with an underscore
- a method with the name of a declared field
- a method named `id` on an aggregate, entity or projection
- a method annotated to return an entity class that already exists, or a collection of one. Return a value object.
- a `@computed` method on an event
- a method with Pydantic's `@computed_field`

An event also refuses a field that holds a value object with a `@computed` method, at any depth. A changed formula would change what a stored event reports. Declare the method on the value object with `@property`, or give the event a value object of its own.

A return annotation can name a class declared later, as in `-> "Address"`. `domain.init()` resolves the name and then checks the type. It raises `IncorrectUsageError` when the type is an entity or is not a legal field type, and `ConfigurationError` when the name matches no class or matches more than one value object.

A subclass can override a `@computed` method. A plain mixin can declare one for the elements that extend it.

______________________________________________________________________

## Deferred annotations

A bare annotation and a `field()`, `auto()` or `timestamp()` call work the same way in a module that uses `from __future__ import annotations`:

```
from __future__ import annotations

from typing import Any

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Catalog")


class Product(Aggregate):
    name: str = field(max_length=50)
    price: float | None = field(min_value=0, default=None)
    stock: int = field(default=0)
    metadata: dict[str, Any] = field(default_factory=dict)
```

Under this import, Python stores each annotation as a string. Protean evaluates each string against the class's module and the class body. A string that names a class declared later in the module does not evaluate yet. A name local to the function that declares the class does not evaluate either. For a bare annotation and for a `field()` call, `domain.init()` resolves the name. It raises `ConfigurationError` and names the field when the name matches no class.

Protean checks a string annotation against the [legal field types](#legal-field-types) once the string evaluates. So `tuple[int, int]` raises under this import as it does without it.

______________________________________________________________________

## How it works

Protean reads each annotation and its `field()` call into a `FieldSpec` object. The `FieldSpec` carries the base Python type, the constraints and the metadata. During class creation, the metaclass resolves every `FieldSpec` into standard Pydantic type annotations. A field for a child entity becomes an association instead, and Protean loads and saves its entities with the parent.

For a deeper look at the resolution process, see the [Field system internals](https://docs.proteanhq.com/dev/concepts/internals/field-system/index.md).
