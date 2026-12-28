# Shadow fields

When a domain element contains a `ValueObject` or `Reference` field, Protean records *shadow fields*: the flat column names that the database stores for that field.

A `Reference` keeps its link value on the instance, and you can read and write it. A value object field keeps only the value object on the instance. Its column names appear in `attributes()` and in the stored record, and the instance holds no attribute under a column name. A repository filter takes a path, such as `billing_address__city`, and refuses the column name.

______________________________________________________________________

## What creates shadow fields

### ValueObject fields

Each field inside an embedded value object produces one shadow field, which names a column of the parent entity's table:

```
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    street: String(max_length=200)
    city: String(max_length=100)
    zip_code: String(max_length=10)


class Customer(Aggregate):
    name: String(max_length=100, required=True)
    billing_address: ValueObjectField(Address)
```

`Customer` gets three shadow fields:

- `billing_address_street`
- `billing_address_city`
- `billing_address_zip_code`

### Reference fields

A `Reference` stores its link, the foreign key, in a shadow field. The link of a child can also be a field that the child declares, as described below for `via`.

```
from protean.fields import Reference, String


class Order(Aggregate):
    placed_by: String(max_length=100)


class LineItem(Entity, part_of="Order"):
    description: String(max_length=200)
    order = Reference("Order")
```

`LineItem` gets one shadow field:

- `order_id` (stores the referenced Order's identifier value)

A child entity that more than one field of its parent holds stores one link per link name. A field with no `via` keeps the default link, such as `order_id`, and each other field names its link with `via`. The parent `Reference` holds each link. Two `HasMany` or `HasOne` fields that name the same link share it. When the `Reference` holds more than one link, a query names each link by its own name, such as `lead_id` and `backup_id`.

With `posts = HasMany("Post", via="writer_uuid")`, `Post` declares `writer_uuid` as a field of its own, and the link has no shadow field. `attributes()` returns the declared field for the link, so its column keeps the declared type, length and constraints. With the annotation `posts: list[Post] = field(via="writer_uuid")`, Protean adds `writer_uuid` to `Post`. If `Post` declares it too, Protean raises `IncorrectUsageError`.

If the target aggregate uses a custom identifier (e.g., `email` with `identifier=True`), the shadow field name of a `Reference`, `HasMany` or `HasOne` field reflects it: `order_email` instead of `order_id`. A child entity annotation keeps `order_id`, the `<parent>_id` name.

______________________________________________________________________

## Naming convention

| Field type  | Shadow field name                    | Example                  |
| ----------- | ------------------------------------ | ------------------------ |
| ValueObject | `{field_name}_{embedded_field_name}` | `billing_address_street` |
| Reference   | `{field_name}_{target_id_field}`     | `order_id`               |

You can override both shadow field names with `referenced_as`.

### Overriding with `referenced_as`

Use `referenced_as` on a Reference field to control the shadow field name (i.e. the database column name):

```
from protean.fields import Reference, String


class LineItem(Entity, part_of="Order"):
    description: String(max_length=200)
    order = Reference("Order", referenced_as="order_number")
```

Without `referenced_as`, the shadow field would be `order_id`. With it, the shadow field becomes `order_number`.

For ValueObject fields, apply `referenced_as` on the inner fields of the Value Object itself:

```
from protean.fields import String
from protean.fields import ValueObject as ValueObjectField


class SupplierAddress(ValueObject):
    street: String(max_length=200, referenced_as="addr_street")
    city: String(max_length=100, referenced_as="addr_city")


class Supplier(Aggregate):
    name: String(max_length=100, required=True)
    billing_address: ValueObjectField(SupplierAddress)
```

Instead of the default `billing_address_street` and `billing_address_city`, the shadow fields become `addr_street` and `addr_city`.

______________________________________________________________________

## Where shadow fields live

Shadow fields are not Pydantic model fields. `model_fields`, `model_dump()` and `model_json_schema()` leave them out. `to_dict()` serializes a value object as a nested dict. A `via` link that the child declares is a model field, so each of these methods includes it.

### Value object columns

A value object field takes a value object. The element has no attribute for a column name:

```
# fragment
with domain.domain_context():
    customer = Customer(
        name="Alice",
        billing_address=Address(street="123 Main", city="NYC", zip_code="10001"),
    )
customer.billing_address.city  # "NYC"
# Customer(name="Alice", billing_address_city="NYC") raises a ValidationError:
#   {"billing_address_city": ["Pass billing_address=Address(...) instead"]}
# customer.billing_address_city raises an AttributeError.
```

You change the value by assigning a new value object:

```
# fragment
customer.billing_address = Address(street="456 Oak", city="LA", zip_code="90001")
```

Setting the field to `None` clears it. `Domain.init()` raises an `IncorrectUsageError` when another field of the element stores a column with the same name as a value object column.

### Reference links

A `Reference` keeps its link value in the instance's `__dict__`. You can pass it as a keyword, read it, and assign it:

```
# fragment
with domain.domain_context():
    line_item = LineItem(description="Pens", order_id="ord-1")
line_item.order_id  # "ord-1"
line_item.order_id = "ord-2"  # Updates the link, marks the entity as changed
```

Assigning a `Reference` to an aggregate also updates its link value.

______________________________________________________________________

## Shadow fields and persistence

Shadow fields let database adapters store value objects and references as flat columns.

### Schema generation

The `attributes()` reflection function returns shadow fields in place of the value object or `Reference` field:

```
from protean.utils.reflection import attributes

attributes(Customer)
# Returns: {
#   "name": <ResolvedField for name>,
#   "id": <ResolvedField for id>,
#   "billing_address_street": <_ShadowField for street>,
#   "billing_address_city": <_ShadowField for city>,
#   "billing_address_zip_code": <_ShadowField for zip_code>,
#   "_version": <ResolvedField for _version>,
# }
```

Database adapters iterate `attributes()` to generate table columns. Each shadow field becomes a separate database column.

### Entity-to-model conversion

When it persists an entity, the database model splits each value object into its columns. It reads each `Reference` link from the instance:

```
Customer instance → {billing_address_street: "123 Main", ...} → INSERT INTO customers
```

### Model-to-entity conversion

When it loads an entity, the database model reads each value object's fields from its columns. It passes them as a dict to `build_from_dict`, the function that the inherited `from_dict` calls. A `from_dict` that the entity class defines does not run on a load:

```
SELECT * FROM customers → {billing_address_street: "123 Main", ...} → build_from_dict(Customer, {"billing_address": {"street": "123 Main", ...}}, rebuild=True)
```

When every column is empty, a `ValueObject` field loads as `None`. An annotation whose type accepts `None`, such as `phone: Phone | None`, also loads as `None`. An annotation whose type refuses `None`, such as `phone: Phone`, loads a `Phone` whose fields are `None`, with or without a default. The columns of `@computed` fields count only when the value object has no other field.

A repository filter names an inner field by its path, as in `filter(billing_address__city="NYC")`. The query layer translates the path to the column.

______________________________________________________________________

## Serialization behavior

| Method           | Shadow fields in output? | What appears instead                                                                    |
| ---------------- | ------------------------ | --------------------------------------------------------------------------------------- |
| `to_dict()`      | No                       | Value object serialized as a nested dict: `{"billing_address": {"street": "...", ...}}` |
| `model_dump()`   | No                       | Only Pydantic model fields (avoid, use `to_dict()`)                                     |
| Attribute access | `Reference` links only   | `line_item.order_id` returns the link value                                             |
| Database         | Yes                      | Stored as individual columns                                                            |
