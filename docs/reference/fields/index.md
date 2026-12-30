# Fields

!!! abstract "Applies to: DDD · CQRS · Event Sourcing"


Fields define the structure and behavior of data within domain elements,
Aggregates, Entities, Value Objects, Commands, and Events. Fields hold data
values, validate them, supply default values, and declare relationships between
domain concepts.

A Python type annotation states the type of a field. `field()`, `auto()` and
`timestamp()` state its rules.

Protean uses Pydantic v2 as its validation and serialization engine, so domain
elements get Rust-core validation performance, JSON Schema generation, and
native serialization. You get these without learning Pydantic's API.

## Defining fields

Annotate each field with its type, and pass its rules to `field()`:

```python
--8<-- "guides/domain-definition/fields/index-page/001/domain.py:product"
```

Read more in [Defining fields](./defining-fields.md).

## Field arguments

Protean fields come with various options to model real-world scenarios effectively.
These include `default`, `choices`, `max_length` and `unique`, among others,
which let you describe each field precisely in the domain model.

Read more in [Arguments](./arguments.md) section.

## Types of fields

### Simple fields

[Simple fields](./simple-fields.md) hold one value of a basic data type, such as a string, an integer or a date.
You use simple fields to define the straightforward data attributes of a model.
You can specify constraints directly in the model's definition. For example,
`max_length` limits a `str` field, and `max_value` and `min_value` limit numeric
fields such as `int` and `float`.

A field annotated with an Enum class models aggregate lifecycle states, and
`field(transitions=...)` enforces the changes between them. See
[Enum fields and `transitions`](./simple-fields.md#status) for details.

### Container fields

[Container fields](./container-fields.md) are used for data types that hold multiple values, such as
lists and dictionaries. Container fields support complex structures. The
annotation, such as `list[str]`, sets the type that every item in the
collection must have. On PostgreSQL, a `list[str]` field maps to an `ARRAY`
column and a `dict` field maps to a `JSON` column.

### Association fields

[Association fields](./association-fields.md) define relationships between different domain models,
such as one-to-one and one-to-many associations. A field annotated with an entity
class holds one child, and a field annotated `list[Child]` holds many.
