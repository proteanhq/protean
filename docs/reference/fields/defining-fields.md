# Defining fields

!!! abstract "Applies to: DDD · CQRS · Event Sourcing"


Protean supports four ways to define fields on domain elements. All four
are fully supported and can be mixed freely within a single class. Choose the
style that reads best for each situation.

## Annotation style (recommended)

Fields are declared as type annotations using Protean's field functions:

```python hl_lines="9-11 16"
--8<-- "guides/domain-definition/fields/defining-fields/001/domain.py:full"
```

This is the recommended style. It reads as a declaration ("description IS a
String"). This style fits domain modeling, where you state what something
**is** instead of assigning it a value.

The annotation style also aligns with how modern Python libraries declare
structured data (dataclasses, Pydantic, attrs). Tools that process annotations
(documentation generators, schema exporters, and IDE inspectors) can discover
fields declared this way.

## Assignment style

Fields are assigned as class variables, using the same field functions:

```python hl_lines="9-10 15-16"
--8<-- "guides/domain-definition/fields/defining-fields/002/domain.py:full"
```

This style is familiar if you have used Django models or earlier versions of
Protean. It reads as "name equals a String with max_length 100." The semantics
are identical to annotation style. Both produce the same runtime behavior,
validation, and persistence.

## Plain type style

A field can state its type as a plain Python annotation:

```python hl_lines="11-15"
--8<-- "guides/domain-definition/fields/defining-fields/006/domain.py:full"
```

A bare annotation of `str`, `int`, `float`, `bool`, `Decimal`, `date` or
`datetime` builds a field with the checks of the matching field function. So
does a `list` of one of these types, or a `dict` with `str` keys and values of
one of these types. `born_on: date` declares the same field as
`born_on: Date(required=True)`. A required bare `str` field refuses `""`. A bare `int`
or `float` field refuses `True` and `False`.

A bare `str` field has no `max_length`. `String()` sets `max_length` to 255, so
`name: str` accepts a value that `name: String(required=True)` refuses.

`field()` sets the rules of a plain type, such as `max_length` and
`min_value`. It takes no `choices`. Use a field function for a field that
needs an option `field()` does not take.

A field is required unless it has a default:

- `name: str = field()` and `born_on: date` are required.
- `nickname: str | None = None` is optional, and its value is `None` when the
  caller passes none.
- `loyalty_points: int = 0` takes `0` when the caller passes none.
- `notes: str | None = field()` is required, and it accepts `None` as its value.
  A SQL database stores a required field in a `NOT NULL` column, so saving
  `None` in `notes` fails there. Declare `notes: str | None = None` to store
  `None`.

`field()` takes two keyword arguments for the default:

| Argument | Meaning |
|---|---|
| `default` | The field's value when the caller passes none. Protean never calls it. |
| `default_factory` | A function of no arguments. Each instance that gets no value gets the function's return value. |

A field takes at most one of the two arguments. Passing both raises
`IncorrectUsageError`. `tags: list[str] = field(default_factory=list)` gives
each `Customer` its own list.

`field()` also takes rule keywords, such as `max_length`, `greater_than` and
`pattern`. Each keyword fits some annotated types. See
[Rule keywords on `field()`](./arguments.md#rule-keywords-on-field) for the
keywords and the types each one fits.

Protean raises `IncorrectUsageError` when `field()` sits on:

- a name with no annotation,
- a `ClassVar` or an `Annotated[...]` annotation,
- a value object, entity or aggregate class, alone or in a `list`, `dict`,
  `tuple` or `set`,
- an annotation that is itself a field declaration, such as
  `orders: HasMany("Order")`,
- a name that starts with `_`.

Protean also raises `IncorrectUsageError` for `field(default=None)` on an
annotation that does not accept `None`, such as `str`. Annotate the field as
`str | None`. Declare a value object field with `ValueObject(...)`, and an
entity with `HasOne(...)` or `HasMany(...)`.

Protean checks each default when it creates the class, and raises
`IncorrectUsageError` when the default is:

- a `list`, `dict` or `set`. Declare `field(default_factory=list)`
  instead.
- a function or a class. Pass it as `field(default_factory=...)`.
- a value the field rejects, such as `quantity: int = "one"`.

The same check covers a plain default such as `tags: list[str] = []`, and a
default given in a Pydantic `Field(...)`. A default whose annotation holds a
string that does not evaluate, such as a class declared later in the module,
gets no type check at class creation. Neither does the default of a field that
a `before`, `wrap` or `plain` field validator receives, because the validator
can convert it. Pydantic validates both when it builds an instance.

`field(default_factory=...)` raises `IncorrectUsageError` when the function
has a positional or keyword parameter with no default. A function that takes
only `*args` or `**kwargs` passes. Protean never calls the factory at class
creation. It validates the factory's return value when it builds an instance.

## Raw Pydantic style

Protean domain elements are Pydantic models internally, so you can declare a
field with an `Annotated` annotation that holds Pydantic's `Field()`. Protean
builds no `FieldSpec` for that field, and Pydantic reads it as written:

```python hl_lines="15"
--8<-- "guides/domain-definition/fields/defining-fields/003/domain.py:full"
```

This is useful as an escape hatch when you need full control over Pydantic's
configuration, for example, complex `Annotated` metadata or a type that no
field function covers.

Pydantic reads these annotations as written: an `Annotated[...]` annotation, a
field whose class attribute is a Pydantic `Field(...)`, and a plain type
outside the list in [Plain type style](#plain-type-style) with no `field()`
call. Pydantic also reads
a name that starts with `_` and a `ClassVar` as written.

## Mixing styles

All four styles can coexist in a single class. Each field is processed
according to its form:

```python hl_lines="14-22"
--8<-- "guides/domain-definition/fields/defining-fields/004/domain.py:full"
```

A field function behaves the same in the annotation style and the assignment
style. A plain type and a raw Pydantic annotation carry only the checks listed
for their style.

---

## Which style should I use?

| Style | Best for | Example |
|---|---|---|
| **Annotation** | Most fields, clean, declarative, and modern | `name: String(max_length=100)` |
| **Assignment** | Teams familiar with Django-style models | `name = String(max_length=100)` |
| **Plain type** | Fields whose rules `field()` takes | `name: str = field(max_length=100)` |
| **Raw Pydantic** | Advanced cases needing direct Pydantic control | `metadata: Annotated[dict, Field(...)]` |

**Recommendation:** Use annotation style as your default. It reads as a
declaration, works well with tooling, and is the style used throughout
Protean's documentation and examples. Reach for assignment style when it
feels more natural for a specific field, and raw Pydantic when you need
capabilities that Protean's field functions don't expose directly.

---

## Deferred annotations

Every style works for a field that a field function or `field()` declares in a
module that uses `from __future__ import annotations`:

```python
--8<-- "guides/domain-definition/fields/defining-fields/005/domain.py:full"
```

Under this import, Python stores each annotation as a string. Protean evaluates
each string against the class's module and the class body. A string that names
a class declared later in the module does not evaluate yet. A name local to
the function that declares the class does not evaluate either. For a bare
annotation on a class that subclasses a base class, Pydantic resolves the name
later. On a decorated class, Pydantic raises `PydanticUserError` for a
function-local name. For a `field()` call, Protean raises `IncorrectUsageError`
and names the field.

An association field such as `ValueObject(...)`, `HasOne(...)` or
`HasMany(...)` stays a string in the annotation position under this import, and
Pydantic raises `PydanticSchemaGenerationError`. Assign an association field,
as in `address = ValueObject(Address)`, in such a module.

---

## How it works

Protean's field functions (`String`, `Integer`, `Float`, etc.) each return a
`FieldSpec` object that carries the base Python type, constraints, and
metadata. A plain type annotation from the list in
[Plain type style](#plain-type-style) also gets a `FieldSpec`, with the checks
of the matching field function. That spec sets no `max_length` on a `str`.
During class creation, the metaclass resolves every `FieldSpec` into standard
Pydantic type annotations. A raw Pydantic annotation gets no `FieldSpec`, and
Pydantic reads it as written.

A field function gives the same field in the annotation style and the
assignment style:

- **Validation** applies the same checks. `String(max_length=50)` enforces the
  same length limit whether written as an annotation or an assignment.
- **Serialization** (`to_dict()`, JSON export) produces the same output.
- **Persistence** stores and retrieves the same data.
- **JSON Schema** generation includes the same constraints.

For a deeper look at the resolution process and the design reasoning behind
supporting multiple styles, see the
[Field system internals](../../concepts/internals/field-system.md).
