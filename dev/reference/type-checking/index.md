# Type Checking

With no plugin, pyright and mypy read the annotations and the `field()` calls in the body of an element class and of its parent elements. Neither checker reads the fields that a mixin declares. In the class form, an element class extends its Protean base, and neither the class nor a parent element has an element decorator. For the class form, both checkers report a constructor call that:

- leaves out a public name annotated with no value, such as `note: str`
- leaves out an annotated `field()` call that passes none of `default`, `default_factory` and `init=False`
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

Protean also ships an optional **mypy plugin** for what a class body does not state. It handles three patterns:

1. **Field factories**: `String()`, `Integer()`, and peers return `FieldSpec` at the class level but resolve to `str`, `int`, etc. at runtime. The plugin maps each factory to its Python type.
1. **Element bases**: a class that subclasses `Aggregate`, `Entity` or another element base gets members at runtime that its class statement does not declare. The plugin adds them during type analysis, so mypy sees the added `id`, a keyword `__init__`, and the `add_<field>()` and `remove_<field>()` methods of a `HasMany` field.
1. **Class keywords**: the plugin makes mypy check the keywords in the class statement of an aggregate, entity, value object, command, event, query, projection or process manager. See [Class keywords](#class-keywords).

For the background on why this is needed, see [Field System Internals](https://docs.proteanhq.com/dev/concepts/internals/field-system/index.md).

## Enabling the plugin

Add the plugin to `[tool.mypy]` in `pyproject.toml` (or an equivalent `mypy.ini` / `setup.cfg`):

```
[tool.mypy]
plugins = ["protean.ext.mypy_plugin"]
```

Field type resolution and the element members are both enabled by this single entry. There are no further flags.

Debug mode: set `PROTEAN_MYPY_DEBUG=1` to print plugin diagnostic traces to stderr while mypy runs.

## Field Type Resolution

Field factories resolve to their Python types:

| Field                               | Resolved Type       |
| ----------------------------------- | ------------------- |
| `String()`                          | \`str               |
| `String(required=True)`             | `str`               |
| `String(default="hello")`           | `str`               |
| `Integer()`                         | \`int               |
| `Float()`                           | \`float             |
| `Boolean()`                         | \`bool              |
| `Date()`                            | \`datetime.date     |
| `DateTime()`                        | \`datetime.datetime |
| `List()`                            | `list`              |
| `Dict()`                            | `dict`              |
| `Identifier(identifier=True)`       | `str`               |
| `Auto(identifier=True)`             | `str`               |
| `ValueObject(Money)`                | \`Money             |
| `ValueObject(Money, required=True)` | `Money`             |
| `Reference(Order)`                  | \`Order             |
| `Reference(Order, required=True)`   | `Order`             |
| `HasOne(Shipment)`                  | \`Shipment          |
| `HasMany(LineItem)`                 | `list[LineItem]`    |

Fields are `Optional` (union with `None`) unless they are `required=True`, have a `default` other than `None`, or are `identifier=True`. Container fields (`List`, `Dict`) always have an implicit default and are never `Optional`. A `default` does not make `ValueObject` or `Reference` non-optional: a value object or reference left out at construction reads as `None`. `HasOne` is always `Optional`, because an association cannot be required at runtime. A target named by string, such as `Reference("Order")`, resolves to `Any`, so the annotation on the field states the type.

## Declaring fields for `mypy --strict`

The typed-annotation form gives every field its real type. mypy checks the annotation against the field call and reports a mismatch as an error:

```
from protean import Aggregate, Entity, ValueObject
from protean.fields import Float, HasMany, String
from protean.fields import ValueObject as ValueObjectField


class Money(ValueObject):
    amount: float = Float(required=True)


class LineItem(Entity, part_of="Order"):
    sku: str = String(required=True)


class Order(Aggregate):
    customer: str = String(required=True, max_length=50)
    note: str | None = String()
    total: Money = ValueObjectField(Money, required=True)
    items: list[LineItem] = HasMany(LineItem)
```

Both of these lines are mypy errors:

```
# fragment
count: int = String(required=True)  # error: str is not int
name: str = String()                # error: the field is optional
```

The assignment form (`customer = String(required=True)`) type-checks the same way. See [ADR-0038](https://docs.proteanhq.com/dev/adr/0038-canonical-field-style-for-mypy-strict/index.md) for why the typed-annotation form is the canonical one.

The annotation-only form (`customer: String(required=True)`) also passes `mypy --strict` in a class that inherits a Protean base. mypy rejects a call in an annotation and keeps no type for it, so the plugin replaces the annotation with `Any` and accepts the field as an optional keyword argument. mypy reports no error when you construct the element by keyword or use the field, but it does not check the field's type. When a function declared to return `str` returns the field, mypy reports `no-any-return`. Move a field to the typed-annotation form to get its real type.

mypy's note for a call with keyword arguments does not name the function, so the plugin accepts any such call in an annotation as a field. A call without keyword arguments counts only when it names a Protean field factory: `label: str()` still reports `valid-type`.

## Element Members

An element class subclasses its base in the class statement, so mypy sees the base's methods and properties, such as `raise_()`, `to_dict()` and `state_`, without the plugin. The plugin adds these members:

- `.id`: the identifier, typed `str`. The plugin adds it to an aggregate, an entity or a projection that declares no identifier field, in any [field form](#declaring-fields-for-mypy-strict). It also adds `.id` when it does not detect the declared identifier, as [Known Limitations](#known-limitations) describes. The [class keyword](#class-keywords) `abstract=True` turns it off on all three kinds. `auto_add_id_field=False` turns it off on an aggregate or an entity. Both keywords also apply to a class that has a decorator and extends its Protean base. When the plugin detects an identifier with another name, such as `pid`, mypy gives `.id` the type `Any` and reports no error on `order.id`. That read raises `AttributeError` at runtime. The [identity types table](https://docs.proteanhq.com/dev/reference/domain-elements/identity/#identity-types) shows the value it holds at runtime.
- a keyword `__init__`
- `add_<field>()` and `remove_<field>()` for each `HasMany` field

Aggregates, entities, value objects, commands, events, projections and queries get a keyword `__init__` built from their Protean field declarations and their plain annotations. A plain annotation such as `note: str` or `note: str = "draft"` is a pydantic field at runtime, and it is accepted as a keyword of its annotated type.

In the `__init__` that the plugin builds for the class form, two kinds of field are required keywords:

- a public name annotated with a Python type and given no value, such as `note: str`
- an annotated `field()` call that passes none of `default`, `default_factory` and `init=False`

Every other keyword is optional, including the added `id` and each field declared with a factory such as `String(required=True)`.

A subclass keeps the required keywords of its parent. To change one, redeclare the field with an annotation, such as `name: str = "unnamed"`. The keyword stays required after `name = "unnamed"`. With two parents that have the field, the first one decides.

The `__init__` leaves out a field declared with `field(init=False)`, so mypy reports a call that passes it. A class that redeclares a parent's field with `init=False` leaves it out too, and so do its subclasses. With two parents, the first parent that declares the field decides. `init` counts only as a literal `True` or `False`. A class that defines its own `__init__` keeps it, because that `__init__` is the one that runs. A class that extends such a class keeps that `__init__` for the same reason.

This section describes the class form. The plugin also gives a class declared with an element decorator its base, as [ADR-0047](https://docs.proteanhq.com/dev/adr/0047-mypy-plugin-subclasses-decorated-elements/index.md) describes, along with the limits of that form. In the class form, a mixin listed as a base stays in the class, as at runtime. A class that extends another element class, such as an aggregate that extends an abstract aggregate, keeps its parent, and its `__init__` takes the parent's fields.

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
Unexpected keyword argument "stream_categroy" for "__init_subclass__" of "BaseAggregate"; did you mean "stream_category"?  [call-arg]
```

The plugin checks a class through an intermediate base too, such as `class Account(Auditable, stream_category="account")` where `Auditable` is an abstract aggregate. It also checks a class that lists a mixin before its Protean base. mypy checks the keywords against the first class in the MRO that defines `__init_subclass__`. When that class is a mixin or a base that defines its own `__init_subclass__(**kwargs)`, mypy accepts every keyword, as it does without the plugin.

The plugin leaves keywords passed as `**opts` unchecked, because mypy's parser drops them.

An aggregate or entity gets no `id` attribute and no `id` keyword in its `__init__` when its class statement holds the literal `abstract=True` or the literal `auto_add_id_field=False`, as at runtime. A subclass of an abstract class can then declare its own identifier, such as `id = Integer(identifier=True)`. On `class Note(Aggregate, auto_add_id_field=False)`, mypy reports `Note(id="x")` as an unexpected keyword.

## Typed framework entry points

- `domain.view_for(Projection)` returns `ReadView[Projection]`, so `.get()` and `.find_by()` return the projection class. `.query` returns a `ReadOnlyQuerySet`, and its results are not typed by projection.
- `QuerySet` chain methods (`filter`, `exclude`, `order_by`, `limit`, `offset`, `only`) return the queryset's own type, so a `ReadOnlyQuerySet` stays read-only through a chain.
- `cls._create_new()` and `cls.from_events(...)` on an event-sourced aggregate return that aggregate's class.
- `@handle` takes an event or command class, an event type string such as `"Customers.CustomerFact.v1"`, or the `"$any"` wildcard. The decorated method keeps its message and result types. The framework calls a handler positionally with the message, so passing the message by keyword is a `call-arg` error. A redelivery that consume-side idempotency skips returns `None`.
- An upcaster declared as `class V1ToV2(Upcaster, event_type=..., from_version=..., to_version=...)` keeps its own class type.

## VS Code

When you run mypy through the VS Code **Mypy Type Checker** extension (`ms-python.mypy-type-checker`), turn off Pylance's strict checker, because it cannot read the plugin. The settings combination:

```
{
    "python.analysis.typeCheckingMode": "off",
    "mypy-type-checker.args": ["--config-file=pyproject.toml"],
    "mypy-type-checker.importStrategy": "fromEnvironment"
}
```

Protean's own repository ships this configuration in its `.vscode/settings.json` for reference.

## Known Limitations

- **Process manager `__init__`**: The plugin does not build the keyword `__init__` of a process manager. mypy builds one from the Pydantic base, with or without the plugin. That `__init__` types each keyword from the field's annotation.

- **The added `id` without the plugin**: When an aggregate, entity or projection declares no identifier, mypy without the plugin and pyright report `id=` in a constructor call as an unknown keyword.

- **`abstract` and `auto_add_id_field` as a name**: The plugin reads only the literal `abstract=True` or `auto_add_id_field=False` in the class statement. A name or an expression in its place still adds the `id`.

- **Autocomplete for added members**: The plugin adds `id` and the `HasMany` methods for mypy only. IDE engines that do not run the plugin, such as Pylance, may not show them in suggestions.

- **Identifiers the plugin does not detect**: The plugin reads only the top-level statements of the class's own body. It detects only a field call with the literal `identifier=True`. When the plugin misses an identifier, mypy accepts `id` on the element. At runtime, the element has no `id` unless that is the identifier's name. The plugin misses these identifiers:

  - an identifier inherited from a parent element
  - an identifier declared inside an `if` statement in the class body
  - an identifier marked with a name or an expression that is true at runtime, such as `identifier=IS_KEY`

- **Annotation-only identifiers are read from the file on disk**: mypy's parser drops the keyword arguments of a call in an annotation. The plugin therefore reads `pid: Identifier(identifier=True)` from the module's file. `mypy -c` checks text that has no file, so the element still gets `id`. With `--shadow-file`, the plugin reads the original file and ignores the shadow file's text. The plugin parses the file with the Python version that runs mypy. When that version cannot parse the file, each element with an annotation-only identifier in the file still gets `id`. This happens when `--python-version` names a newer version and the file uses that version's syntax.
