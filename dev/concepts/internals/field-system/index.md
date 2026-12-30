# Field system

Protean's field system lets you define domain model attributes using a domain-friendly vocabulary (`String(max_length=100)`, `Float(min_value=0)`, `HasMany("Product")`) while Pydantic v2 handles validation, serialization, and JSON Schema generation.

Three pieces make that work: the `FieldSpec` abstraction, the translation from Protean's vocabulary into Pydantic's, and the reasoning behind supporting three field definition styles.

______________________________________________________________________

## FieldSpec: the translation layer

Every Protean field function (`String`, `Integer`, `Float`, `Decimal`, `Boolean`, `Date`, `DateTime`, `Text`, `Identifier`, `Auto`, `Status`, `Custom`, `List`, `Dict`) returns a `FieldSpec` instance. A FieldSpec is a plain Python object that carries four things:

1. **The base Python type**: `str`, `int`, `float`, `bool`, `datetime.date`, `datetime.datetime`, `list[T]`, etc.
1. **Constraints in Protean's vocabulary**: `max_length`, `min_length`, `max_value`, `min_value`, `greater_than`, `less_than`, `pattern`.
1. **Protean-specific metadata**: `identifier`, `unique`, `referenced_as`, `field_kind`. Concepts that have no Pydantic equivalent.
1. **Behavioral flags**: `required`, `default`, `choices`, which affect how the type and field are resolved.

FieldSpec has three resolution methods:

- `resolve_type()` produces the final Python type annotation. For example, `choices=("a", "b")` becomes `Literal["a", "b"]`, and `required=False` wraps the type in `Optional[...]`.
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
| `required=True`          | No default set (Pydantic enforces presence); a string also gets `Field(min_length=1)`          |
| `required=False`         | Type becomes `Optional[T]`, `default=None`                                                     |
| `default="hello"`        | `Field(default="hello")`                                                                       |
| `choices=("a", "b")`     | Type becomes `Literal["a", "b"]`                                                               |
| `identifier=True`        | `Field(json_schema_extra={"identifier": True}, default_factory=...)`                           |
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

## Why three definition styles

Protean supports three ways to define fields. The example declares each field in the [plain type style](#plain-type-style):

```
# fragment
from protean.fields import field


class Product(Entity, part_of=Catalogue):
    name: str | None = field(max_length=50, default=None)  # a length rule
    price: float | None = field(min_value=0, default=None)  # a number rule
    sku: str | None = None  # no rule
```

### Field-function annotation style

Fields are declared as type annotations with field functions:

```
# fragment
name: String(max_length=50)
```

This reads as "name IS a String", a declaration of what the attribute is. Domain modelers think about structure in the same way. Python also keeps extending annotations as the mechanism for declarative metadata: PEP 526 (variable annotations), PEP 593 (`Annotated`), and PEP 649 (deferred evaluation) all build on them.

From an implementation perspective, annotation style also matches how Pydantic works. Pydantic discovers fields through `__annotations__`, so fields declared as annotations are already where Pydantic expects them. The metaclass replaces the FieldSpec with a resolved `Annotated[...]` type and lets Pydantic proceed normally.

### Assignment style

Fields are assigned as class variables:

```
# fragment
name = String(max_length=50)
```

This style is familiar from Django models and earlier versions of Protean. It reads as "name equals a String with max_length 50." The semantics are identical to annotation style.

Assignment style requires more metaclass work. The metaclass must find the FieldSpec in the class namespace, generate a synthetic annotation, inject it into `__annotations__`, and remove the original FieldSpec before Pydantic's metaclass runs. This is additional machinery, but it produces the same result.

### Plain type style

A plain Python annotation, alone or with `field()` or a plain default, declares a field:

```
# fragment
score: float = 0.0
tags: list[str] = field(default_factory=list)
```

The metaclass builds a FieldSpec with the checks of the matching field function from a plain annotation of `str`, `int`, `float`, `bool`, `Decimal`, `date` or `datetime`. It also builds a FieldSpec from `time` or `bytes`, which have no field function. The FieldSpec of a `time` field refuses a UTC offset, and the FieldSpec of a `bytes` field reads base64 text. A `list` or `set` of one of these types and a `dict` with `str` keys and values of one of these types build a FieldSpec too. The items and values can also be `bytes | None`, `datetime | None` or `time | None`. So `score: float = 0.0` declares the same field as `score = Float(default=0.0)`. A bare `str` sets no `max_length`, and `String()` sets it to 255.

The metaclass leaves a bare annotation of any other legal type, such as an Enum or a value object, to Pydantic. It raises `IncorrectUsageError` for an annotation outside the [legal field types](https://docs.proteanhq.com/dev/reference/fields/defining-fields/#legal-field-types). It also leaves the plain annotations of a class that Protean builds from another class, such as a fact event.

### Why not pick one

A framework could enforce a single style. Protean chose to support all three because:

1. **Backward compatibility**: Assignment style is the convention from Protean's earlier field system and from Django. Requiring migration to a new syntax would impose unnecessary churn on existing codebases.
1. **Zero cost**: All three styles resolve to the same Pydantic internals. There is no runtime performance difference. The metaclass handles normalization once at class creation time.

The recommendation is plain type style for new code.

______________________________________________________________________

## Protean-specific metadata

Pydantic has no concept of `unique`, `identifier`, or `referenced_as`. These are Protean concerns. Protean reads `unique` when it generates the database schema, `identifier` to find the identity field for repository operations, and `referenced_as` to name the persistence column.

These values are stored in Pydantic's `json_schema_extra` parameter, a dictionary that Pydantic attaches to the field's JSON Schema output but otherwise ignores for validation. This is the standard extension point for framework-specific metadata.

Protean's adapter layers (database adapters, serializers, relationship resolvers) read this metadata from the model's schema. Protean can add new concepts in the future by extending FieldSpec's constructor and storing the new values in `json_schema_extra`. Neither Pydantic nor the user-facing syntax has to change.

______________________________________________________________________

## What Pydantic integration delivers

Because domain elements are standard Pydantic models after FieldSpec resolution, they benefit from Pydantic's core machinery:

- **Validation** using Pydantic's Rust core, type coercion, constraint checking, nested model validation.
- **Serialization** via `to_dict()`, which handles domain-specific concerns (skipping Reference fields, serializing nested ValueObject/Reference data at the domain level, and converting datetimes to JSON-safe strings). This is the canonical serialization method for all domain elements.
- **JSON Schema generation** via `model_json_schema()`. A constraint that Pydantic runs maps to its JSON Schema keyword. `max_length` becomes `maxLength` on a string, `maxItems` on a list and `maxProperties` on a typed dict such as `dict[str, int]`. On `Dict()` and on `dict[str, Any] | list[Any]`, Pydantic writes `maxLength` beside the `anyOf`, and a JSON Schema validator applies `maxLength` only to strings. `choices` becomes `enum`. A `pattern` appears as the `_pattern` key, because Pydantic does not run it.
- **Nested ValueObject validation**: Because ValueObject classes are Pydantic models, embedding them in an Aggregate or Entity produces proper nested validation and nested JSON Schema with `$ref` and `$defs`.

Do not use Pydantic's `model_dump()` on domain elements

While `model_dump()` is inherited from Pydantic, it does not handle domain-specific serialization correctly. It includes Reference fields, omits shadow fields, and returns raw `datetime` objects. Always use `to_dict()` instead.

______________________________________________________________________

## Edge cases and design decisions

### `required=True` with an explicit `default`

If the user writes `String(required=True, default="hello")`, the field has a default value and is effectively optional from Pydantic's perspective. Protean honors the default and emits a `UserWarning` about the contradiction. The safe behavior is to give the default precedence. The field can always be constructed.

### `choices` alongside `max_length`

When `choices` is active, the type becomes `Literal[...]`, making Pydantic's runtime `max_length` validation redundant (Literal restricts exact values). However, `max_length` stays on the field, because database adapters still need it for VARCHAR column sizing. The constraint serves different purposes at different layers.

### `identifier=True` on non-String fields

This is allowed. An `Integer(identifier=True)` is valid. Protean adds a `default_factory` that generates the identity to an `auto()` field, an `Auto` field and an `Identifier(identifier=True)` field that have no default of their own. Any other identifier, such as `Integer(identifier=True)` or `String(identifier=True)`, is required unless the user gives it a `default` or a `default_factory`.

### Mutable defaults

A field function such as `List(default=[])` takes a mutable default. Protean converts a `list` or `dict` default to a `default_factory` that copies the given value. Each instance then gets its own list or dict.

A field declared by its annotation gets a check at class creation instead. Protean raises `IncorrectUsageError` for a `list`, `dict` or `set` default, for a function or class passed as the default, and for a default the field rejects. It covers the class's own annotations and two cases where the class takes a field from a base: an inherited field that gets a plain value with no annotation, and an annotated attribute of a base that is not a Pydantic model. The plain value can come from the class body. Over a field that a Protean element declares, it can also come from a plain mixin or from another element class. A `list`, `dict` or `set` value from a mixin is allowed, and each instance gets its own copy. The check skips an inherited field that the class body assigns a `Field(...)`. A Pydantic `Field(...)` default on the class's own annotation or on a mixin attribute raises.

The type check builds a Pydantic `TypeAdapter` for the field, with the class's `model_config`, and validates the default with it. Protean evaluates each string inside the annotation, such as the `"Order"` in `list["Order"]`, against the class's module and the class body. It skips the type check in six cases:

- A string in the annotation does not evaluate, such as a class declared later in the module or a name local to the function that declares the class.
- A string sits inside a form other than a union, `Annotated[...]` or a generic such as `list[...]` or `typing.List[...]`, such as the `["int"]` in `Callable[["int"], int]`.
- Pydantic cannot build a validator for the annotation yet, for example when it names a value object whose own annotation does not evaluate.
- A `field_validator` in `before`, `wrap` or `plain` mode, or a `validator` with `pre=True`, receives the field. Protean reads the validators Pydantic collects for the class, where a validator overrides a base's validator of the same name. Such a validator can turn the default into a value the type accepts.
- `copy.deepcopy()` raises `TypeError` or `copy.Error` on the default. Protean validates a copy because validation can consume the default, such as an iterator.
- The class is one the framework builds, such as a fact event, whose defaults copy the source element's. Protean skips every check for it.

In the first five cases, Pydantic validates the default when it builds an instance.

### `String()` with no arguments

Returns a FieldSpec with `max_length=255`, `required=False`, no explicit default. Resolves to `Annotated[Optional[str], Field(default=None, max_length=255)]`. A bare `String()` is an optional string field with a max of 255 characters and a default of None.

### Distinguishing Text from String

`Text()` sets `field_kind="text"` in `json_schema_extra`. Both resolve to `str` at the Python/Pydantic level. The distinction exists for database adapters, VARCHAR vs TEXT/CLOB. Encoding it as metadata rather than a different Python type keeps the Pydantic model simple while giving adapters the information they need.

### Conflict between annotation and assignment

If a field name has a field function in both positions, as in `name: String() = String(max_length=50)`, the assignment takes precedence. Protean emits a warning that names the field. A plain type annotation with a field function assignment, as in `name: str = String(max_length=50)`, declares the field once and emits no warning.

### `from __future__ import annotations` (PEP 563)

When `from __future__ import annotations` is active, Python stores each annotation as a string, so `String(max_length=50)` becomes the string `"String(max_length=50)"`. Protean evaluates each string annotation on its own, against the class's module and the class body, before it resolves the fields. The string evaluates back to the FieldSpec, so annotation style works under deferred evaluation.

An association field in the annotation position, such as `address: ValueObject(Address)`, stays a string. Protean looks for association fields among the annotations before it evaluates any string, so it does not find this one. Pydantic then raises `PydanticSchemaGenerationError`.

A string that names a class declared later in the module does not evaluate when the class is built. A name local to the function that declares the class does not evaluate either, because the class's module does not hold it. Protean leaves a bare annotation with such a name to Pydantic, and holds a `field()` call with one until `domain.init()`. `domain.init()` resolves each name, builds each held `field()` call and rebuilds the class. It raises `ConfigurationError` when no class has the name.

### IDE type checkers and `FieldSpec`

A checker reads an annotated field, such as `name: str = field(max_length=50)`, with no plugin or setting. `dataclass_transform` tells a checker to build the constructor from the class's annotations and `field()` calls. The metaclass of the Pydantic element kinds carries it, and the base class that aggregates and entities share carries its own. pyright reads the one on the metaclass for every kind. mypy reads the one on the base class for aggregates and entities, and the one on the metaclass for the other kinds.

Because annotation-style fields place a `FieldSpec` instance (a function call like `String(max_length=100)`) in the annotation position, static type checkers that validate annotation forms may flag them. Pyright and Pylance, for example, report `reportInvalidTypeForm` errors since a FieldSpec is not a type in the traditional sense. It is a compile-time descriptor that the metaclass resolves before Pydantic ever sees the class.

To suppress these errors, add a `pyrightconfig.json` at the project root:

```
{
  "reportInvalidTypeForm": false
}
```

Projects scaffolded with `protean new` include this file automatically. If you are adding Protean to an existing project and your IDE shows type errors on field annotations, this is likely the fix.

For **mypy** users, Protean ships an optional mypy plugin that resolves FieldSpec return types to their underlying Python types (`String → str`, `Integer → int`, etc.). Enable it in `pyproject.toml`:

```
[tool.mypy]
plugins = ["protean.ext.mypy_plugin"]
```

______________________________________________________________________

## Association fields are not data fields

Association fields (`HasOne`, `HasMany`) are not data fields. They declare relationships between domain elements. Protean resolves them in the repository layer and leaves them out of validation. The metaclass intercepts them, removes them from the class before Pydantic processes it, and stores them separately in `__protean_associations__`.

This means associations do not appear in JSON Schema output. `to_dict()` still includes the values of `HasMany` and `HasOne` fields. Associations are resolved when aggregates are loaded from or persisted to a repository.
