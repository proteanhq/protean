# Shadow fields

When a domain element contains a `ValueObject` or `Reference` field, Protean creates *shadow fields*, internal attributes that store the flattened data needed for database persistence. Shadow fields bridge the gap between the domain model (where you work with rich objects) and the database layer (where data is stored in flat columns).

______________________________________________________________________

## What creates shadow fields

### ValueObject fields

Each field inside an embedded Value Object produces one shadow field on the parent entity:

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

Each `Reference` produces a shadow field, the foreign key:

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

A child entity that more than one annotated field of its parent holds stores one link per annotated field. A field with no `via` keeps the default link, such as `order_id`, and each other field names its link with `via`. The parent `Reference` holds each link. Two `HasMany` or `HasOne` fields that hold one child type share one link.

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

Shadow fields are stored in the Python instance's `__dict__`, **not** as Pydantic model fields. This means:

- `model_fields` does not include them.
- `model_dump()` does not serialize them (use `to_dict()` instead).
- `model_json_schema()` does not list them.
- `to_dict()` serializes the parent VO/Reference, not the shadow fields directly.

This is by design. Shadow fields are a persistence concern, not a domain model concern. In the domain model, you access `customer.billing_address` (an `Address` instance). The database stores `billing_address_street`, `billing_address_city`, and `billing_address_zip_code` as separate columns.

______________________________________________________________________

## Lifecycle

### Initialization

When you create an entity, Protean sets its shadow fields in three stages:

**1. Extraction.** Protean detects the shadow field names from the class metadata. Any matching keyword arguments are extracted from `kwargs` before Pydantic validation:

```
# fragment
with domain.domain_context():
    customer = Customer(
        name="Alice",
        billing_address_street="123 Main",  # Extracted as shadow kwarg
        billing_address_city="NYC",  # Extracted as shadow kwarg
        billing_address_zip_code="10001",  # Extracted as shadow kwarg
    )
```

**2. Preservation.** Protean pushes the extracted values onto a thread-local stack (`_init_context`) because Pydantic's `__init__` clears `__dict__` during validation.

**3. Restoration.** In `model_post_init()`, Protean writes the shadow values back to `__dict__`. If a ValueObject field was not explicitly provided, Protean reconstructs it from the shadow values:

```
# fragment
# These two are equivalent:
with domain.domain_context():
    Customer(
        name="Alice",
        billing_address=Address(street="123 Main", city="NYC", zip_code="10001"),
    )
    Customer(
        name="Alice",
        billing_address_street="123 Main",
        billing_address_city="NYC",
        billing_address_zip_code="10001",
    )
```

### Assignment

When you assign to a ValueObject or Reference field, the descriptor automatically updates the shadow fields:

```
# fragment
customer.billing_address = Address(street="456 Oak", city="LA", zip_code="90001")
# Automatically sets:
#   customer.__dict__["billing_address_street"] = "456 Oak"
#   customer.__dict__["billing_address_city"] = "LA"
#   customer.__dict__["billing_address_zip_code"] = "90001"
```

Setting a field to `None` clears the shadow fields.

### Direct access

Shadow fields can be read and written directly:

```
# fragment
customer.billing_address_street  # "456 Oak"
customer.billing_address_street = "789 Pine"  # Updates shadow, marks entity as changed
```

______________________________________________________________________

## Shadow fields and persistence

Shadow fields are the mechanism that lets database adapters store Value Objects and References as flat columns.

### Schema generation

The `attributes()` reflection function (used by database adapters) returns shadow fields instead of the parent VO/Reference:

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

When persisting, the adapter reads shadow field values from `__dict__`:

```
Customer instance → {billing_address_street: "123 Main", ...} → INSERT INTO customers
```

### Model-to-entity conversion

When loading, the adapter passes shadow field values as keyword arguments:

```
SELECT * FROM customers → {billing_address_street: "123 Main", ...} → Customer(billing_address_street="123 Main", ...)
```

The entity's `model_post_init()` reconstructs the ValueObject from the shadow values.

______________________________________________________________________

## Serialization behavior

| Method         | Shadow fields in output? | What appears instead                                                        |
| -------------- | ------------------------ | --------------------------------------------------------------------------- |
| `to_dict()`    | No                       | VO serialized as nested dict: `{"billing_address": {"street": "...", ...}}` |
| `model_dump()` | No                       | Only Pydantic model fields (avoid, use `to_dict()`)                         |
| Direct access  | Yes                      | `customer.billing_address_street` returns the value                         |
| Database       | Yes                      | Stored as individual columns                                                |

If you need shadow field values in serialized output, access them directly from the instance.
