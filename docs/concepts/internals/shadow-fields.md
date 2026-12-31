# Shadow fields

When a domain element holds a value object, or a child entity links to its
parent, Protean records *shadow fields*: the flat column names that the
database stores for that field.

A child entity keeps its parent link on the instance, and you can read and write it. A value object
field keeps only the value object on the instance. Its column names appear in
`attributes()` and in the stored record, and the instance holds no attribute
under a column name. A repository filter takes a path, such as
`billing_address__city`, and refuses the column name.

---

## What creates shadow fields

### Value object fields {#valueobject-fields}

Each field inside an embedded value object produces one shadow field, which
names a column of the parent entity's table:

```python
--8<-- "concepts/internals/shadow-fields/001/domain.py:value_object"
```

`Customer` gets three shadow fields:

- `billing_address_street`
- `billing_address_city`
- `billing_address_zip_code`

### Parent links {#reference-fields}

When an aggregate or entity holds a child entity in a `list[Child]` or
`Child | None` field, Protean adds two attributes to the child: the parent
object, such as `order`, and its link, such as `order_id`. The link is the
foreign key, and Protean stores it in a shadow field. The child declares neither.

```python
--8<-- "concepts/internals/shadow-fields/001/domain.py:reference"
```

`LineItem` gets one shadow field:

- `order_id` (stores the referenced Order's identifier value)

A child entity that more than one field of its parent holds stores one link
per link name. A field with no `via` keeps the default link, such as
`order_id`, and each other field names its link with `via`. Two fields that use
the same link raise `IncorrectUsageError`. When a child holds more than one
link, a query names each link by its own name, such as `lead_id` and
`backup_id`. A query names any other link that `via` adds
`<parent>_<identifier>`, such as `order_id`. When the child has another field or
attribute of that name, a query names the link by its own name.

With `posts: list[Post] = field(default_factory=list, via="writer_uuid")`,
Protean adds `writer_uuid` to `Post`. If `Post` declares it too, Protean raises
`IncorrectUsageError`.

The link is named `<parent>_id` when the parent has a custom identifier too. An
`Order` identified by `email` gives its children `order_id`.

---

## Naming convention

| Field type | Shadow field name | Example |
|---|---|---|
| Value object | `{field_name}_{embedded_field_name}` | `billing_address_street` |
| Parent link | `{parent}_id`, or the name in `via` | `order_id` |

### Renaming the stored column

A [database model](../../guides/change-state/database-models.md) gives a shadow
field another stored name (the database column name). The shadow field keeps its
own name:

```python
--8<-- "concepts/internals/shadow-fields/002/domain.py:reference_stored_name"
```

The database stores the link in `order_number`, and `attributes(LineItem)` lists
`order_id`.

The database model of an element renames the shadow fields of its value objects
too:

```python
--8<-- "concepts/internals/shadow-fields/002/domain.py:value_object_stored_name"
```

The database stores the values in `addr_street` and `addr_city`.
`attributes(Supplier)` lists `billing_address_street` and
`billing_address_city`.

---

## Where shadow fields live

Shadow fields are not Pydantic model fields. `model_fields`, `model_dump()`
and `model_json_schema()` leave them out. `to_dict()` serializes a value
object as a nested dict.

### Value object columns

A value object field takes a value object. The element has no attribute for a
column name:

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

### Link values {#reference-links}

A child entity keeps its link value in the instance's `__dict__`. You can pass
it as a keyword, read it, and assign it:

```python
# fragment
--8<-- "concepts/internals/shadow-fields/001/domain.py:reference_access"
```

Assigning the parent object, as in `line_item.order = order`, also updates the
link value.

---

## Shadow fields and persistence

Shadow fields let database adapters store value objects and parent links as flat
columns.

### Schema generation

The `attributes()` reflection function returns shadow fields in place of the
value object or the parent object:

```python
--8<-- "concepts/internals/shadow-fields/001/domain.py:attributes"
```

Database adapters iterate `attributes()` to generate table columns. Each
shadow field becomes a separate database column.

### Entity-to-model conversion

When it persists an entity, the database model splits each value object into
its columns. It reads each parent link from the instance:

```
Customer instance → {billing_address_street: "123 Main", ...} → INSERT INTO customers
```

### Model-to-entity conversion

When it loads an entity, the database model reads each value object's fields
from its columns. It passes them as a dict to `build_from_dict`, the function
that the inherited `from_dict` calls. A `from_dict` that the entity class
defines does not run on a load:

```
SELECT * FROM customers → {billing_address_street: "123 Main", ...} → build_from_dict(Customer, {"billing_address": {"street": "123 Main", ...}}, rebuild=True)
```

When every column is empty, an annotation whose type accepts `None`, such as
`phone: Phone | None`, loads as `None`. An annotation whose type refuses `None`, such as `phone: Phone`,
loads a `Phone` whose fields are `None`, with or without a default. The columns
of `@computed` fields count only when the value object has no other field.

A repository filter names an inner field by its path, as in
`filter(billing_address__city="NYC")`. The query layer translates the path to
the column.

---

## Serialization behavior

| Method | Shadow fields in output? | What appears instead |
|---|---|---|
| `to_dict()` | No | Value object serialized as a nested dict: `{"billing_address": {"street": "...", ...}}` |
| `model_dump()` | No | Only Pydantic model fields (avoid, use `to_dict()`) |
| Attribute access | Parent links only | `line_item.order_id` returns the link value |
| Database | Yes | Stored as individual columns |
