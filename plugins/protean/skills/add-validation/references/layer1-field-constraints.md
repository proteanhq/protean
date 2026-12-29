# Layer 1: Field Constraints

Field constraints validate each field's value when it is assigned, in `__init__` and in `__setattr__`. A failure raises `ValidationError` with a dict of field name to messages.

## Available Constraints

A field with no default is required. `| None = None` makes a field optional.

Two kinds of field refuse an empty value unless they pass `min_length=0`:

- A required `list`, `set` or `dict`
- A `str` with no `| None`, with or without a default

### Fields that hold no child entity

| Parameter | Type | Description |
|-----------|------|-------------|
| `default` | any | Value the field takes when none is passed |
| `default_factory` | callable | Called to make the value when none is passed. A default value that is a list, a set or a dict needs it |
| `choices` | list | Value must be one of the listed values. A `list`, `set` or `dict` field does not take it. To allow the members of an Enum class only, annotate the field with the class |
| `validators` | list | Custom validator callables (see [custom-validator](../../custom-validator/SKILL.md)) |

### `str` fields

| Parameter | Type | Description |
|-----------|------|-------------|
| `max_length` | int | Maximum character count (default: no limit) |
| `min_length` | int | Minimum character count. `min_length=0` lets a required field hold an empty string |
| `sanitize` | bool | Clean unsafe HTML with `bleach.clean()`: it escapes disallowed tags and removes disallowed attributes and HTML comments (default: off; set `True` per field, or domain-wide via `[field_defaults] sanitize`) |

### Number fields

| Parameter | Type | Description |
|-----------|------|-------------|
| `min_value` | number | Minimum allowed value |
| `max_value` | number | Maximum allowed value |
| `precision`, `scale` | int | Total digits, and digits after the decimal point, on a `Decimal` field |

### Identity fields

| Parameter | Type | Description |
|-----------|------|-------------|
| `identifier` | bool | Marks the field as the entity's unique id. The field is then unique and takes no `default`. The caller passes the value, unless the field has a `default_factory` or is declared with `auto(identifier=True)`, which generates one |
| `unique` | bool | Value must be unique across all instances |

## Related

- [custom-validator](../../custom-validator/SKILL.md): Custom validators for `validators=[]`
- [Layer 2](./layer2-value-object-invariants.md): VO invariants for concept rules
