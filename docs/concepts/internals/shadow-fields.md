# Shadow fields

When a domain element contains a `ValueObject` or `Reference` field, Protean
records *shadow fields*: the flat column names that the database stores for
that field. The domain model works with rich objects. The database stores flat
columns.

The two field types use shadow fields in different ways. A `Reference` keeps
its link value on the instance, and you can read and write it. A value object
field keeps only the value object on the instance. Its column names exist only
in the database model.

---

## What creates shadow fields

### ValueObject fields

Each field inside an embedded Value Object produces one shadow field on the
parent entity:

```python
--8<-- "concepts/internals/shadow-fields/001/domain.py:value_object"
```

`Customer` gets three shadow fields:

- `billing_address_street`
- `billing_address_city`
- `billing_address_zip_code`

### Reference fields

Each `Reference` produces a shadow field, the foreign key:

```python
--8<-- "concepts/internals/shadow-fields/001/domain.py:reference"
```

`LineItem` gets one shadow field:

- `order_id` (stores the referenced Order's identifier value)

A child entity that more than one annotated field of its parent holds stores
one link per annotated field. A field with no `via` keeps the default link,
such as `order_id`, and each other field names its link with `via`. The parent
`Reference` holds each link. Two `HasMany` or `HasOne` fields that hold one
child type share one link.

If the target aggregate uses a custom identifier (e.g., `email` with
`identifier=True`), the shadow field name of a `Reference`, `HasMany` or
`HasOne` field reflects it: `order_email` instead of `order_id`. A child
entity annotation keeps `order_id`, the `<parent>_id` name.

---

## Naming convention

| Field type | Shadow field name | Example |
|---|---|---|
| ValueObject | `{field_name}_{embedded_field_name}` | `billing_address_street` |
| Reference | `{field_name}_{target_id_field}` | `order_id` |

You can override both shadow field names with `referenced_as`.

### Overriding with `referenced_as`

Use `referenced_as` on a Reference field to control the shadow field name
(i.e. the database column name):

```python
--8<-- "concepts/internals/shadow-fields/002/domain.py:reference_referenced_as"
```

Without `referenced_as`, the shadow field would be `order_id`. With it,
the shadow field becomes `order_number`.

For ValueObject fields, apply `referenced_as` on the inner fields of the
Value Object itself:

```python
--8<-- "concepts/internals/shadow-fields/002/domain.py:value_object_referenced_as"
```

Instead of the default `billing_address_street` and `billing_address_city`,
the shadow fields become `addr_street` and `addr_city`.

---

## Where shadow fields live

Shadow fields are not Pydantic model fields. `model_fields`, `model_dump()`
and `model_json_schema()` leave them out. `to_dict()` serializes a value
object as a nested dict.

### Value object columns

A value object field takes its value only as an object. The element has no
attribute for a column name:

```python
# fragment
--8<-- "concepts/internals/shadow-fields/001/domain.py:object_only"
```

You change the value by assigning a new value object:

```python
# fragment
--8<-- "concepts/internals/shadow-fields/001/domain.py:assignment"
```

Setting the field to `None` clears it. `Domain.init()` raises an
`IncorrectUsageError` when another field of the element stores a column with
the same name as a value object column.

### Reference links

A `Reference` keeps its link value in the instance's `__dict__`. You can pass
it as a keyword, read it, and assign it:

```python
# fragment
--8<-- "concepts/internals/shadow-fields/001/domain.py:reference_access"
```

Assigning a `Reference` to an aggregate also updates its link value.

---

## Shadow fields and persistence

Shadow fields let database adapters store value objects and references as flat
columns.

### Schema generation

The `attributes()` reflection function returns shadow fields in place of the
value object or `Reference` field:

```python
--8<-- "concepts/internals/shadow-fields/001/domain.py:attributes"
```

Database adapters iterate `attributes()` to generate table columns. Each
shadow field becomes a separate database column.

### Entity-to-model conversion

When it persists an entity, the database model splits each value object into
its columns. It reads each `Reference` link from the instance:

```
Customer instance → {billing_address_street: "123 Main", ...} → INSERT INTO customers
```

### Model-to-entity conversion

When it loads an entity, the database model builds each value object from its
columns. It passes the built object to the entity:

```
SELECT * FROM customers → {billing_address_street: "123 Main", ...} → Customer(billing_address=Address(street="123 Main", ...))
```

When every column of an optional value object is empty, the field loads as
`None`. A required value object loads as an object whose fields are `None`.

Repository filters use the column names, as in
`filter(billing_address_city="NYC")`.

---

## Serialization behavior

| Method | Shadow fields in output? | What appears instead |
|---|---|---|
| `to_dict()` | No | Value object serialized as a nested dict: `{"billing_address": {"street": "...", ...}}` |
| `model_dump()` | No | Only Pydantic model fields (avoid, use `to_dict()`) |
| Attribute access | `Reference` links only | `line_item.order_id` returns the link value |
| Database | Yes | Stored as individual columns |
