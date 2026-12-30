# Shadow fields

When a domain element contains a `ValueObject` or `Reference` field, Protean records *shadow fields*: the flat column names that the database stores for that field.

A `Reference` keeps its link value on the instance, and you can read and write it. A value object field keeps only the value object on the instance. Its column names appear in `attributes()` and in the stored record, and the instance holds no attribute under a column name. A repository filter takes a path, such as `billing_address__city`, and refuses the column name.

______________________________________________________________________

## What creates shadow fields

### ValueObject fields

Each field inside an embedded value object produces one shadow field, which names a column of the parent entity's table:

```
from protean.fields import field


class Address(ValueObject):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)
    zip_code: str | None = field(max_length=10, default=None)


class Customer(Aggregate):
    name: str = field(max_length=100)
    billing_address: Address | None = None
```

`Customer` gets three shadow fields:

- `billing_address_street`
- `billing_address_city`
- `billing_address_zip_code`

### Reference fields

A `Reference` stores its link, the foreign key, in a shadow field. The link of a child can also be a field that the child declares, as described below for `via`.

```
class Order(Aggregate):
    placed_by: str | None = field(max_length=100, default=None)
    items: list["LineItem"] = field(default_factory=list)


class LineItem(Entity, part_of="Order"):
    description: str | None = field(max_length=200, default=None)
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

The `ValueObject` and `Reference` field functions take another shadow field name in `referenced_as`. An annotated field takes no `referenced_as`. For a child entity annotation, `via` on the parent's field names the link.

### Renaming the stored column

A [database model](https://docs.proteanhq.com/dev/guides/change-state/database-models/index.md) gives a shadow field another stored name (the database column name). The shadow field keeps its own name:

```
class LineItemMemoryModel(DatabaseModel, part_of=LineItem, database_type="memory"):
    order_id = "order_number"
```

The database stores the link in `order_number`, and `attributes(LineItem)` lists `order_id`.

The database model of an element renames the shadow fields of its value objects too:

```
class SupplierAddress(ValueObject):
    street: str | None = field(max_length=200, default=None)
    city: str | None = field(max_length=100, default=None)


class Supplier(Aggregate):
    name: str = field(max_length=100)
    billing_address: SupplierAddress | None = None


class SupplierMemoryModel(DatabaseModel, part_of=Supplier, database_type="memory"):
    billing_address_street = "addr_street"
    billing_address_city = "addr_city"
```

The database stores the values in `addr_street` and `addr_city`. `attributes(Supplier)` lists `billing_address_street` and `billing_address_city`.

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
#   "billing_address_street": <_ShadowField for street>,
#   "billing_address_city": <_ShadowField for city>,
#   "billing_address_zip_code": <_ShadowField for zip_code>,
#   "id": <ResolvedField for id>,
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
