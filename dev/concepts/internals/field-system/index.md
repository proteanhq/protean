# Field system

Protean's field system lets you define domain model attributes using a domain-friendly vocabulary (`str = field(max_length=100)`, `float = field(min_value=0)`, `list[Product] = field(default_factory=list)`) while Pydantic v2 handles validation, serialization, and JSON Schema generation.

Three pieces make that work: the `FieldSpec` abstraction, the translation from Protean's vocabulary into Pydantic's, and the metaclass that turns each annotation into a field.

______________________________________________________________________

## FieldSpec: the translation layer

The metaclass builds a `FieldSpec` from the annotation of a field and its `field()`, `auto()` or `timestamp()` call. A FieldSpec is a plain Python object that carries four things:

1. **The base Python type**: `str`, `int`, `float`, `bool`, `datetime.date`, `datetime.datetime`, `list[T]`, etc.
1. **Constraints in Protean's vocabulary**: `max_length`, `min_length`, `max_value`, `min_value`, `greater_than`, `less_than`, `pattern`.
1. **Protean-specific metadata**: `identifier`, `unique`, `transitions`. Concepts that have no Pydantic equivalent.
1. **Behavioral settings**: `default`, `default_factory`, `choices`, which affect how the type and field are resolved.

FieldSpec has three resolution methods:

- `resolve_type()` produces the final Python type annotation. For example, `choices=["a", "b"]` becomes `Literal["a", "b"]`, and `str | None` becomes `Optional[str]`.
- `resolve_field()` produces a Pydantic `Field(...)` with translated constraints.
- `resolve_annotated()` combines both into `Annotated[resolved_type, resolved_field]`, which is what Pydantic consumes.

### Vocabulary translation

The user writes constraints in Protean's domain vocabulary. FieldSpec translates them to Pydantic's API vocabulary:

| Protean (what you write) | Pydantic (what runs)                                                                           |
| ------------------------ | ---------------------------------------------------------------------------------------------- |
| `max_length=50`          | `Field(max_length=50)`                                                                         |
| `min_length=1`           | `Field(min_length=1)`                                                                          |
| `max_value=100`          | `Field(le=100)`                                                                                |
| `min_value=0`            | `Field(ge=0)`                                                                                  |
| `less_than=100`          | `Field(lt=100)`                                                                                |
| `greater_than=0`         | `Field(gt=0)`                                                                                  |
| `pattern=r"[A-Z]{3}"`    | An `AfterValidator` that runs `re.fullmatch`, and `Field(json_schema_extra={"_pattern": ...})` |
| No default               | No default set (Pydantic enforces presence)                                                    |
| `str` with no \`         | None\`                                                                                         |
| \`str                    | None = None\`                                                                                  |
| `default="hello"`        | `Field(default="hello")`                                                                       |
| `default_factory=list`   | `Field(default_factory=list)`                                                                  |
| `choices=["a", "b"]`     | Type becomes `Literal["a", "b"]`                                                               |
| `field(identifier=True)` | `Field(json_schema_extra={"identifier": True})`                                                |
| `auto(identifier=True)`  | `Field(json_schema_extra={"identifier": True}, default_factory=...)`                           |
| `unique=True`            | `Field(json_schema_extra={"unique": True})`                                                    |

Some translations happen at the type level (`choices` becomes `Literal`), some at the field level (`max_length`), and some are stored as metadata only (`unique`). FieldSpec handles all three through its resolution methods.

### FieldSpec disappears at class creation time

The metaclass runs before Pydantic processes the class. It replaces every FieldSpec with the resolved `Annotated[type, Field(...)]` form. By the time Pydantic's `ModelMetaclass.__new__` executes, it sees a standard Pydantic model:

```
# fragment
from protean.fields import field


# What you write:
class Product(Entity, part_of=Catalogue):
    name: str = field(max_length=50)
    price: float = field(min_value=0, default=0.0)
    status: str = field(choices=["active", "discontinued"], default="active")


from typing import Annotated, Literal

from pydantic import BaseModel, Field


# What Pydantic sees after metaclass resolution:
class Product(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=50)]
    price: Annotated[float, Field(ge=0, default=0.0)]
    status: Annotated[
        Literal["active", "discontinued"], Field(default="active", min_length=1)
    ]
```

Pydantic has no awareness that FieldSpec ever existed, by design: FieldSpec is a compile-time translation layer, not a runtime abstraction. After resolution, Protean domain elements ARE Pydantic models with full access to validation, serialization, JSON Schema generation, and the broader Pydantic ecosystem.

______________________________________________________________________

## How a declaration becomes a field

You declare a field with a Python annotation. The annotation states the type, and `field()`, `auto()` or `timestamp()` states the rules:

```
# fragment
from protean.fields import field


class Product(Entity, part_of=Catalogue):
    name: str | None = field(max_length=50, default=None)  # a length rule
    price: float | None = field(min_value=0, default=None)  # a number rule
    sku: str | None = None  # no rule
```

Pydantic discovers fields through `__annotations__`, so each field is already where Pydantic expects it. The metaclass replaces the annotation with the resolved `Annotated[...]` type and lets Pydantic proceed.

### Annotations with no `field()` call

A plain annotation, alone or with a plain default, declares a field:

```
# fragment
score: float = 0.0
tags: list[str] = field(default_factory=list)
```

The metaclass builds a FieldSpec from a plain annotation of `str`, `int`, `float`, `bool`, `Decimal`, `date`, `datetime`, `time`, `timedelta` or `bytes`. The FieldSpec of a `time` field refuses a UTC offset. The FieldSpec of a `timedelta` field refuses [text with two readings](https://docs.proteanhq.com/dev/reference/fields/simple-fields/#text-for-a-timedelta-field). The FieldSpec of a `bytes` field reads base64 text. A `list` or `set` of one of these types and a `dict` with `str` keys and values of one of these types build a FieldSpec too. The items and values can also be `bytes | None`, `datetime | None`, `time | None` or `timedelta | None`. A bare `str` sets no `max_length`.

The metaclass leaves a bare annotation of any other legal type, such as an Enum or a value object, to Pydantic. It raises `IncorrectUsageError` for an annotation outside the [legal field types](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#legal-field-types). It also leaves the plain annotations of a class that Protean builds from another class, such as a fact event.

______________________________________________________________________

## Protean-specific metadata

Pydantic has no concept of `unique` or `identifier`. These are Protean concerns. Protean reads `unique` when it generates the database schema, and `identifier` to find the identity field for repository operations.

These values are stored in Pydantic's `json_schema_extra` parameter, a dictionary that Pydantic attaches to the field's JSON Schema output but otherwise ignores for validation. This is the standard extension point for framework-specific metadata.

Protean's adapter layers (database adapters, serializers, relationship resolvers) read this metadata from the model's schema. Protean can add new concepts in the future by extending FieldSpec's constructor and storing the new values in `json_schema_extra`. Neither Pydantic nor the user-facing syntax has to change.

______________________________________________________________________

## What Pydantic integration delivers

Because domain elements are standard Pydantic models after FieldSpec resolution, they benefit from Pydantic's core machinery:

- **Validation** using Pydantic's Rust core, type coercion, constraint checking, nested model validation.
- **Serialization** via `to_dict()`, which handles domain-specific concerns (leaving out the parent object, serializing nested value objects and child entities, and converting datetimes to JSON-safe strings). This is the canonical serialization method for all domain elements.
- **JSON Schema generation** via `model_json_schema()`. A constraint that Pydantic runs maps to its JSON Schema keyword. `max_length` becomes `maxLength` on a string, `maxItems` on a list and `maxProperties` on a dict. On `dict[str, Any] | list[Any]`, Pydantic writes `maxLength` beside the `anyOf`, and a JSON Schema validator applies `maxLength` only to strings. `choices` becomes `enum`. A `pattern` appears as the `_pattern` key, because Pydantic does not run it.
- **Nested ValueObject validation**: Because ValueObject classes are Pydantic models, embedding them in an Aggregate or Entity produces proper nested validation and nested JSON Schema with `$ref` and `$defs`.

Do not use Pydantic's `model_dump()` on domain elements

While `model_dump()` is inherited from Pydantic, it does not handle domain-specific serialization correctly. It leaves out child entities and parent links, and returns raw `datetime` objects. Always use `to_dict()` instead.

______________________________________________________________________

## Edge cases and design decisions

### A default on a type that refuses `None`

With `status: str = "draft"`, a caller can leave `status` out, and the field takes the default. The annotation decides whether the field accepts `None`, so `status=None` raises a `ValidationError`.

### `choices` alongside `max_length`

When `choices` is active, the type becomes `Literal[...]`, making Pydantic's runtime `max_length` validation redundant (Literal restricts exact values). However, `max_length` stays on the field, because database adapters still need it for VARCHAR column sizing. The constraint serves different purposes at different layers.

### `identifier=True` on other types than `str`

An identifier can be a `str`, an `int` or a `uuid.UUID`. Protean raises `IncorrectUsageError` for any other type, and for `str | None`. An `auto()` field gets a `default_factory` that generates the identity. An identifier declared with `field(identifier=True)` is required, unless you give it a `default_factory`. It refuses a `default`.

### Mutable defaults

Protean checks each default at class creation. It raises `IncorrectUsageError` for a `list`, `dict` or `set` default, for a function or class passed as the default, and for a default the field rejects. It covers the class's own annotations and two cases where the class takes a field from a base: an inherited field that gets a plain value with no annotation, and an annotated attribute of a base that is not a Pydantic model. The plain value can come from the class body. Over a field that a Protean element declares, it can also come from a plain mixin or from another element class. A `list`, `dict` or `set` value from a mixin is allowed, and each instance gets its own copy. The check skips an inherited field that the class body assigns a `Field(...)`. A Pydantic `Field(...)` default on the class's own annotation or on a mixin attribute raises.

The type check builds a Pydantic `TypeAdapter` for the field, with the class's `model_config`, and validates the default with it. Protean evaluates each string inside the annotation, such as the `"Order"` in `list["Order"]`, against the class's module and the class body. It skips the type check in six cases:

- A string in the annotation does not evaluate, such as a class declared later in the module or a name local to the function that declares the class.
- A string sits inside a form other than a union, `Annotated[...]` or a generic such as `list[...]` or `typing.List[...]`, such as the `["int"]` in `Callable[["int"], int]`.
- Pydantic cannot build a validator for the annotation yet, for example when it names a value object whose own annotation does not evaluate.
- A `field_validator` in `before`, `wrap` or `plain` mode, or a `validator` with `pre=True`, receives the field. Protean reads the validators Pydantic collects for the class, where a validator overrides a base's validator of the same name. Such a validator can turn the default into a value the type accepts.
- `copy.deepcopy()` raises `TypeError` or `copy.Error` on the default. Protean validates a copy because validation can consume the default, such as an iterator.
- The class is one the framework builds, such as a fact event, whose defaults copy the source element's. Protean skips every check for it.

In the first case, the [timing table](#timing-of-the-default-checks) says when Protean checks the default. In the next four, Pydantic validates the default when it builds an instance.

### Timing of the default checks

The table says when a refused default raises, for a field that a Protean element class declares. The default can come from that class, from the body of a subclass or from a plain mixin of a subclass. A late name is one that Python cannot resolve while it creates the class.

| Annotation of the field                                                              | Function, class or mutable value as a plain value | Function, class or mutable value in `field(default=...)` | Value that the field rejects |
| ------------------------------------------------------------------------------------ | ------------------------------------------------- | -------------------------------------------------------- | ---------------------------- |
| No late name                                                                         | Class creation                                    | Class creation                                           | Class creation               |
| A late `type` statement with no `field()`                                            | Class creation                                    | `domain.init()`                                          | `domain.init()`              |
| Another late name, on a field that uses `field()` or holds a `time` or a `timedelta` | Class creation                                    | `domain.init()`                                          | `domain.init()`              |
| Another late name, on any other field                                                | Class creation                                    | Not possible                                             | First instance               |

An error at class creation or at `domain.init()` is an `IncorrectUsageError`. The first instance that takes the default raises `ValidationError`. A mutable value from a plain mixin raises only when the field rejects it, at the time in the last column. When a `before`, `wrap` or `plain` Pydantic validator receives the field, a rejected value raises at the first instance in every row.

### `str` with no `max_length`

A bare `name: str` is a required field that refuses an empty string and sets no limit on length. Database adapters read `max_length` to size a column, so they give such a field a column type for text of any length, such as `TEXT` on MySQL. On an element that a database stores, an identifier, an indexed field and a unique field need a `max_length`. An `auto()` identifier on the `uuid` strategy needs none, because its text is a 36-character UUID.

### A `field()` call with no annotation

`name = field(max_length=50)` gives the metaclass rules and no type. Protean raises `IncorrectUsageError` and asks for the annotation.

### `from __future__ import annotations` (PEP 563)

When `from __future__ import annotations` is active, Python stores each annotation as a string, so `str | None` becomes the string `"str | None"`. Protean evaluates each string annotation on its own, against the class's module and the class body, before it resolves the fields.

A string that names a class declared later in the module does not evaluate when the class is built. A name local to the function that declares the class does not evaluate either, because the class's module does not hold it. Protean leaves a bare annotation with such a name to Pydantic, and holds a `field()` call with one until `domain.init()`. `domain.init()` resolves each name, builds each held `field()` call and rebuilds the class. When the name belongs to a `type` statement with no `field()`, `domain.init()` replaces the name with the statement's value and builds the field's `FieldSpec`. It raises `ConfigurationError` for a name that stays unresolved.

### IDE type checkers and `FieldSpec`

A checker reads an annotated field, such as `name: str = field(max_length=50)`, with no plugin or setting. `dataclass_transform` tells a checker to build the constructor from the class's annotations and `field()` calls. The metaclass of the Pydantic element kinds carries it, and the base class that aggregates and entities share carries its own. pyright reads the one on the metaclass for every kind. mypy reads the one on the base class for aggregates and entities, and the one on the metaclass for the other kinds.

Protean also ships an optional mypy plugin. It adds checks for what the annotations do not show, such as the `id` that Protean adds. See [Type checking](https://docs.proteanhq.com/dev/reference/type-checking/index.md).

______________________________________________________________________

## Child entity fields are not data fields

A field that holds child entities, such as `items: list[LineItem]` or `address: ShippingAddress | None`, is not a data field. It declares a relationship between an aggregate and its entities. The metaclass removes the field from the class before Pydantic processes it, and sets a descriptor under the same name. When the annotation names a class that is not defined yet, such as `list["LineItem"]`, `domain.init()` replaces the field. Protean runs the rules of the field, such as `max_length`, with the `@invariant.post` checks.

This means child entity fields do not appear in JSON Schema output. `to_dict()` still includes their values. Protean loads and persists the children with their aggregate.
