# Type Checking

Type checking a Protean domain needs no plugin. Set up mypy in `pyproject.toml`:

```
[tool.mypy]
python_version = "3.12"
check_untyped_defs = true
```

`check_untyped_defs` makes mypy check the body of a function that has no annotations. Set up pyright in the same file:

```
[tool.pyright]
pythonVersion = "3.12"
typeCheckingMode = "standard"
```

The [mypy plugin](#mypy-plugin) is an optional aid. It adds checks for what the annotations do not show, such as the `id` that Protean adds. With no plugin, both checkers report a read of that `id`. Declare an identifier, such as `order_id: str = auto(identifier=True)`, and both checkers know it.

Both checkers read the annotations and the `field()` calls in the body of an element class and of its parent elements. Neither checker reads the fields that a mixin declares. Both checkers report a constructor call that:

- leaves out a [required keyword](#constructor-keywords)
- passes a value of the wrong type
- passes an argument by position
- passes a field declared with `field(init=False)`

```
# fragment
class Order(Aggregate):
    name: str = field(max_length=50)
    note: str | None = None


Order(name="Books")
Order(note="Gift")  # error: name is missing
Order(name=None)    # error: name takes a str
```

Both checkers also compare the `default` or `default_factory` of a `field()` call with the annotation. They compare `choices` when the call passes neither of the two. A `field()` call that passes `transitions` gets no check of `default`, `default_factory` or `choices`.

When a field has a `converter`, pyright takes the type of its constructor keyword from the converter's parameter. mypy takes it from the annotation.

## Constructor keywords

Each public name that the class body annotates is a keyword of the constructor, with the type of its annotation. A name annotated with `ClassVar` is not a keyword. The constructor requires two kinds of field:

- a name annotated with no value, such as `note: str`
- an annotated `field()` call that passes none of `default`, `default_factory` and `init=False`

Every other keyword is optional. A field declared with `auto()` is optional too.

A subclass keeps the required keywords of its parent. To change one, redeclare the field with an annotation, such as `name: str = "unnamed"`. The keyword stays required after `name = "unnamed"`. With two parents that have the field, the first one decides.

The constructor leaves out a field declared with `field(init=False)`. A subclass that redeclares a parent's field with `init=False` leaves it out too. A checker reads `init` only as a literal `True` or `False`.

A class that defines its own `__init__` keeps it.

## Declaring fields for `mypy --strict`

The annotation gives every field its type. mypy checks the default against the annotation and reports a mismatch as an error, with or without the plugin:

```
from protean import Aggregate, Entity, ValueObject
from protean.fields import field


class Money(ValueObject):
    amount: float


class LineItem(Entity, part_of="Order"):
    sku: str


class Order(Aggregate):
    customer: str = field(max_length=50)
    note: str | None = None
    total: Money
    items: list[LineItem] = field(default_factory=list)
```

Both of these lines are mypy errors:

```
# fragment
count: int = field(default="none")               # error: str is not int
name: str = field(max_length=50, default=None)   # error: None is not str
```

[ADR-0050](https://docs.proteanhq.com/dev/adr/0050-annotation-states-the-type-field-states-the-rules/index.md) explains why the annotation states the type.

## Mypy plugin

The plugin adds five checks, and the [class keyword](#class-keywords) check of the Pydantic kinds:

| Check                             | What mypy knows with the plugin                                 |
| --------------------------------- | --------------------------------------------------------------- |
| [Added `id`](#added-id)           | The type of the `id` that Protean adds                          |
| [`auto()` fields](#auto-fields)   | The annotations that the domain's identity type accepts         |
| [Shared types](#shared-types)     | The `type` statement that a value comes from                    |
| [`choices` lists](#choices-lists) | The values that the field accepts                               |
| [Child links](#child-links)       | The parent's identifier and the parent object on a child entity |

### Setup

Add the plugin to `[tool.mypy]` in `pyproject.toml`, or to `mypy.ini` or `setup.cfg`:

```
[tool.mypy]
plugins = ["protean.ext.mypy_plugin"]
```

### Identity type

The first two checks and the child link use the domain's [`identity_type`](https://docs.proteanhq.com/dev/reference/configuration/#identity_type). The plugin reads the setting from the files that `Domain` reads: `.domain.toml`, `domain.toml`, and a `pyproject.toml` with a `[tool.protean]` section. It looks in two places:

- the folder of mypy's config file and up to two folders above it, where the first file found counts. A `pyproject.toml` with no `[tool.protean]` section also ends this search
- every folder below mypy's config file, except a folder whose name starts with a dot and a virtual environment

A file that sets no `identity_type` counts as `string`. The type is also `string` when the plugin finds no file.

When the files set different identity types, the plugin gives the added `id` the type `Any` and skips the check of `auto()` fields. This happens in a repository with two domains that set different identity types.

Protean can refuse a file, for example when it names an environment variable that is not set. The type is then `Any` as well. In a file below mypy's own folder, an unset variable in a top-level setting that Protean does not know, such as `database_uri`, has the same effect.

mypy reports one error when both of these hold:

- the refused file is the one that the plugin reads for mypy's own folder
- a class that mypy checks gets the added `id` or has an `auto()` field

```
shop.py:5: error: Cannot read the domain's identity_type from domain.toml: Environment variable UNSET_VAR is not set  [misc]
```

mypy checks the affected modules again after a config file changes. The mypy daemon reads the files once, so run `dmypy restart` after a change.

### Added `id`

Protean adds an `id` field to an aggregate, an entity or a projection that declares no identifier. With the plugin, mypy knows the field and accepts it as an optional keyword:

| `identity_type` | Type of `id` |
| --------------- | ------------ |
| `string`        | `str`        |
| `integer`       | `int`        |
| `uuid`          | `uuid.UUID`  |

```
# fragment
class Order(Aggregate):
    name: str = field(max_length=50)


Order(name="Books").id           # str on a `string` domain
Order(name="Books", id="o-1")
Order(name="Books", id=1)        # error: id takes a str
```

Without the plugin, mypy and pyright report `order.id` and the keyword `id`.

mypy reports a read of `id` on a class whose identifier has another name:

```
# fragment
class Customer(Aggregate):
    customer_id: str = auto(identifier=True)


Customer().id                    # error: "Customer" has no attribute "id"
```

The [class keywords](#class-keywords) `abstract=True` and `auto_add_id_field=False` turn the added `id` off. A subclass of an abstract class can then declare its own, such as `id: int = field(identifier=True)`. A read of `id` on a class with either keyword has the type `Any` when the class has no identifier and inherits no `id`.

### `auto()` fields

The plugin reports an `auto()` field whose annotation does not match the domain's identity type. At runtime, an annotation that accepts `None`, such as `ref: str | None = auto()`, raises `IncorrectUsageError` when Python creates the class. For a type in the table that does not match, `domain.init()` raises `ConfigurationError`.

| `identity_type` | Accepted annotations |
| --------------- | -------------------- |
| `string`        | `str`                |
| `integer`       | `int`                |
| `uuid`          | `uuid.UUID`, `str`   |

An abstract class can declare an `auto()` field with any annotation in the table. The plugin reports the mismatch on the first concrete subclass.

A [shared type](#shared-types) counts as the type it names. On a `string` domain, `number: int = auto()` gives this error:

```
shop.py:6: error: "auto()" field "number" is annotated "int", and the domain's identity_type is "string". Annotate it "str"  [assignment]
```

### Shared types

A shared type is a `type` statement that names one class, such as `type CustomerId = str` or `type Email = Annotated[str, field(max_length=254)]`. Without the plugin, mypy treats each one as its base type. With the plugin, a field annotated with a shared type has that shared type. The exception is a field whose own [`choices` list](#choices-lists) gives it a `Literal` type, because the `Literal` type replaces the shared type.

mypy reports a value read from a field of one shared type when a constructor call or a field assignment gives the value to a field of another:

```
# fragment
type CustomerId = str
type OrderId = str


class Customer(Aggregate):
    customer_id: CustomerId = auto(identifier=True)


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: CustomerId


def reassign(order: Order, customer: Customer) -> None:
    order.customer_id = customer.customer_id
    order.customer_id = "c-1"
    order.customer_id = order.order_id    # error: OrderId is not CustomerId
    Order(customer_id="c-1")
    Order(customer_id=order.order_id)     # error: OrderId is not CustomerId
```

For a field that has a shared type, a constructor call, a field assignment and the field's default accept a plain value of the base type. mypy reports a plain value given to a variable, a return value or a function argument that is annotated with a shared type.

```
# fragment
def cancel(order_id: OrderId) -> None: ...


cancel("o-1")             # error: str is not OrderId
cancel(order.order_id)
```

A variable with no annotation takes the type of the field that it is read from. For a field that has a shared type, the variable takes the shared type. Annotate the variable with the base type to give it a plain value later:

```
# fragment
type Quantity = int


class Line(Entity):
    quantity: Quantity = 0


def count(line: Line) -> None:
    total = line.quantity
    total += 1            # error: int is not Quantity
    units: int = line.quantity
    units += 1
```

The plugin leaves these `type` statements as mypy reads them:

- a union, a `dict`, a tuple, a callable or a generic type
- a statement that names an enum, a protocol, a `TypedDict` class, a `NamedTuple` class, `object` or `bool`
- a statement that names another shared type, such as `type BuyerId = CustomerId`, which mypy reads as `CustomerId`
- a statement inside a class or a function
- a statement in an installed library

### `choices` lists

A `choices` list gives a field a `Literal` type when each of these is true:

- The list is written in the `field()` call assigned to that field.
- The list has at least one item, and each item is a `str`, `int` or `bool` literal.
- The annotation is the type of the items, a shared type of it, or either one with `| None`.

mypy then reports another value in a constructor call or an assignment:

```
# fragment
class Shirt(Aggregate):
    size: str = field(choices=["S", "M", "L"])


Shirt(size="M")
Shirt(size="XL")          # error: "XL" is not one of the choices
```

mypy also reports a variable of type `str`. Annotate the variable with `Literal["S", "M", "L"]`. An optional field also accepts `None`.

In these cases the field keeps the type of its annotation, and mypy accepts any value of that type:

- a list held in a name, such as `choices=SIZES`
- an item held in a name, such as `choices=["S", SIZE_M]`
- a union of two types, such as `int | str`
- an annotation of another type than the items, such as `float` with `choices=[1, 2]`

An [Enum](https://docs.proteanhq.com/dev/reference/fields/simple-fields/index.md) gives the report in every checker.

A `choices` list inside a [shared type](#shared-types) gives no `Literal` type. mypy accepts a value outside the list, and Protean raises `ValidationError` at run time:

```
# fragment
type Size = Annotated[str, field(choices=["S", "M", "L"])]


class Jacket(Aggregate):
    size: Size


Jacket(size="XL")         # no mypy error, ValidationError at run time
```

### Child links

A child entity holds its parent's identifier and its parent. With the plugin, mypy knows both attributes:

```
# fragment
class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity):
    sku: str


def show(item: OrderItem) -> None:
    item.order_id         # OrderId
    item.order            # Order


OrderItem(sku="A1", order_id="o-1")    # error: unexpected keyword
```

The link is named `<parent>_id`, or has the name that [`via`](https://docs.proteanhq.com/dev/reference/fields/association-fields/index.md) gives. Its type is the annotation of the parent's identifier. When the parent has the added `id`, the link has the domain's identity type. `domain.init()` refuses a child that declares the link's name itself.

When `via` is held in a name, annotate the name with `Final`, such as `VIA: Final = "order_ref"`. With any other name, mypy knows only the parent object.

mypy and pyright report a constructor call that passes either attribute. Protean accepts both keywords at runtime.

The parent and the child can be in two modules. The plugin finds the parent's module by reading the `.py` files below the folder of mypy's config file. A run that names only the child's file also checks the parent's module.

The mypy daemon finds the parents when it starts. Run `dmypy restart` after you add a parent in another module.

## Class keywords

Each element base declares its class keywords in a typed `__init_subclass__`. A checker can then check the keywords in a class statement such as `class OrderRepository(Repository, part_of=Order)`.

The plain-class kinds are application services, command handlers, database models, domain services, event handlers, event-sourced repositories, projectors, query handlers, repositories, subscribers and upcasters. The eight Pydantic kinds are aggregates, entities, value objects, commands, events, queries, projections and process managers. Their metaclass is a subclass of Pydantic's `ModelMetaclass`. pyright and mypy skip the keyword check for a class with that metaclass.

| Checker                 | Plain-class kinds                                               | Pydantic kinds                                                  |
| ----------------------- | --------------------------------------------------------------- | --------------------------------------------------------------- |
| pyright                 | Reports a wrong name and a wrong type                           | Reports nothing                                                 |
| mypy without the plugin | Reports a wrong name (`call-arg`) and a wrong type (`arg-type`) | Reports nothing                                                 |
| mypy with the plugin    | Reports a wrong name (`call-arg`) and a wrong type (`arg-type`) | Reports a wrong name (`call-arg`) and a wrong type (`arg-type`) |

When a valid keyword is close to the wrong name, mypy names it:

```
Unexpected keyword argument "stream_categroy" for "__init_subclass__" of "Aggregate"; did you mean "stream_category"?  [call-arg]
```

The plugin checks a class through an intermediate base too, such as `class Account(Auditable, stream_category="account")` where `Auditable` is an abstract aggregate. It also checks a class that lists a mixin before its Protean base. mypy checks the keywords against the first class in the MRO that defines `__init_subclass__`. When that class is a mixin or a base that defines its own `__init_subclass__(**kwargs)`, mypy accepts every keyword, as it does without the plugin.

The plugin leaves keywords passed as `**opts` unchecked, because mypy's parser drops them.

## Typed framework entry points

- `domain.view_for(Projection)` returns `ReadView[Projection]`, so `.get()` and `.find_by()` return the projection class. `.query` returns a `ReadOnlyQuerySet`, and its results are not typed by projection.
- `QuerySet` chain methods (`filter`, `exclude`, `order_by`, `limit`, `offset`, `only`) return the queryset's own type, so a `ReadOnlyQuerySet` stays read-only through a chain.
- `cls._create_new()` and `cls.from_events(...)` on an event-sourced aggregate return that aggregate's class.
- `@handle` takes an event or command class, an event type string such as `"Customers.CustomerFact.v1"`, or the `"$any"` wildcard. The decorated method keeps its message and result types. The framework calls a handler positionally with the message, so passing the message by keyword is a `call-arg` error. A redelivery that consume-side idempotency skips returns `None`.
- An upcaster declared as `class V1ToV2(Upcaster, event_type=..., from_version=..., to_version=...)` keeps its own class type.

## VS Code

When you use the mypy plugin through the VS Code **Mypy Type Checker** extension (`ms-python.mypy-type-checker`), turn off Pylance's strict checker, because it cannot read the plugin. With no plugin, Pylance reads Protean classes as pyright does, and you can leave it on. The settings for the plugin:

```
{
    "python.analysis.typeCheckingMode": "off",
    "mypy-type-checker.args": ["--config-file=pyproject.toml"],
    "mypy-type-checker.importStrategy": "fromEnvironment"
}
```

Protean's own repository ships this configuration in its `.vscode/settings.json` for reference.

## Known limitations

- **Calls that hide their arguments:** The plugin checks no shared type in `Order(**data)` or in a `cls(...)` call inside a class method.
- **Lists of a shared type:** The plugin does not compare the items of a list. A field annotated `list[CustomerId]` takes `[order.order_id]` with no error. mypy infers `list[OrderId]` for the variable in `ids = [order.order_id]`, and reports `ids` where a `list[str]` is expected. Annotate the variable, as in `ids: list[str] = [order.order_id]`.
- **Comparison of two shared types:** With `strict_equality`, mypy reports `order.order_id == customer.customer_id`, because the two types never overlap.
- **Reserved names:** mypy and pyright do not know the names in an aggregate's `reserved` option. A retained `@apply` method that uses one, such as `self.items.append(...)`, needs `# type: ignore[attr-defined]` on that line for mypy.
- **Undetected identifiers:** The plugin reads only a literal `True` or `False` for `identifier`, `abstract` and `auto_add_id_field`. It does not read the fields of a mixin. A class whose identifier is marked `identifier=IS_KEY`, returned by a helper function, or declared in a mixin, still gets the added `id` in mypy.
- **Child links outside the project folder:** The plugin finds a parent in another module only when both files are below the folder of mypy's config file, or when the child's module imports the parent's. When the two files are in separate source folders, list both folders in `mypy_path`.
- **Editor suggestions:** An IDE engine that does not run the plugin, such as Pylance, does not suggest the added `id`, the link or the parent object.
