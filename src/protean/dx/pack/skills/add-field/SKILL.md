---
name: add-field
description: Add fields to Protean domain elements (aggregates, entities, value objects). Guides you through choosing the field's type annotation, setting its rules with field(), and placing the field correctly. Use when the user asks to "add a field", "add an attribute", "add a property", "I need to store [data]", "add a new field to [aggregate/entity]", or describes data that needs to be tracked. Covers simple fields, child entities, child lists, value objects, links to another aggregate, field validation, custom validators, and rewriting code that uses the old field functions with protean upgrade.
license: Apache-2.0
compatibility: "Requires Python 3.12+, protean framework"
metadata:
  author: proteanhq
  version: "0.1"
  category: workflow
  composes: [aggregate, entity, value-object]
  diagnostic_codes: [UNBOUNDED_INDEXED_STRING, UNINDEXED_FILTER_PATH, ENUM_COMPARED_WITH_RAW_VALUE, PLAIN_ALIAS_FIELD_TYPE]
---

# Add Field

Guide for adding fields to Protean domain elements. A field has two parts: an annotation
that states its type, and a `field()` call that states its rules and its default.

## Information to gather

Before adding a field:

- [ ] **Target element**: Which aggregate, entity, or value object?
- [ ] **Data purpose**: What does this field represent?
- [ ] **Data type**: Text, number, date, boolean, relationship?
- [ ] **Required or optional?**
- [ ] **Default value?**
- [ ] **Validation rules?** Length, range, format, cross-field?
- [ ] **Relationship?** Does the field hold a child entity, a value object, or the id of another aggregate?

## Process

### Step 1: Choose where the field goes

| Target | When | Patterns |
|--------|------|----------|
| **Aggregate** | Root domain object | See [aggregate](../aggregate/SKILL.md) |
| **Entity** | Child object within an aggregate (has identity) | See [entity](../entity/SKILL.md): always needs `part_of="AggName"` |
| **Value Object** | Immutable descriptive concept (no identity) | See [value-object](../value-object/SKILL.md) |

### Step 2: Choose the field type

#### Decision: Simple field or value object

**Use a simple field** when the data is a single value with no behavior:

```python
from decimal import Decimal

email: str = field(max_length=254)
price: Decimal = field(precision=19, scale=4, min_value=Decimal("0.01"))
```

Use `Decimal` for money. `float` stores binary floating-point values, so amounts drift
when you add them up.

**Use a value object** when the data has multiple related attributes, behavior, or should
be reusable:

```python
from protean.fields import field


class Money(ValueObject):
    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3)


class Invoice(Aggregate):
    number: str = field(max_length=20)
    total: Money | None = None  # amount and currency always travel together
```

**Rule of thumb**: If you see two fields that always travel together (amount + currency,
street + city), extract a value object. See [refactor-extract-value-object](../refactor-extract-value-object/SKILL.md).

#### Decision: List of entities or list of values

**Name an entity in the list** when each item has identity and behavior:

```python
# LineItem is an entity with its own identity
line_items: list["LineItem"] = field(default_factory=list)
```

**Name a simple type in the list** when the items have no identity:

```python
tags: list[str] = field(default_factory=list)  # Just strings, no identity
```

#### Quick field type reference

| Data | Declaration | Used for |
|------|-------------|----------|
| Short text | `name: str = field(max_length=100)` | names, codes |
| Long text | `description: str` | descriptions, notes |
| One of a fixed set | `status: OrderStatus`, an Enum class | statuses, categories |
| Whole number | `quantity: int` | counts, quantities |
| Money | `price: Decimal = field(precision=19, scale=4)` | prices, totals, balances |
| Measurement | `weight: float` | weights, ratios, coordinates |
| True or false | `is_active: bool = True` | flags |
| Date only | `birth_date: date` | birth dates, expiry dates |
| Date and time | `scheduled_at: datetime` | schedules, deadlines |
| Time of creation or last save | `created_at: datetime = timestamp(on="create")` | audit timestamps |
| Generated id | `order_id: str = auto(identifier=True)` | ids that Protean generates |
| Id the caller passes | `sku: str = field(identifier=True, max_length=50)` | natural keys |
| One child entity | `shipping_info: "ShippingInfo \| None" = None` | one-to-one |
| Many child entities | `items: list["LineItem"] = field(default_factory=list)` | one-to-many |
| Value object | `total: Money` | money, addresses |
| Link to another aggregate | `customer_id: str` | the other aggregate's id |
| Simple list | `tags: list[str] = field(default_factory=list)` | tags, codes |
| Key and value pairs | `metadata: dict[str, Any] = field(default_factory=dict)` | metadata |

Import `field`, `auto` and `timestamp` from `protean.fields`.

A child entity needs no field for its parent. `item.order` and `item.order_id` work as soon
as the item joins the order.

### Step 3: Configure field parameters

A field with no default is required. `| None = None` makes a field optional, and
`field(..., default=None)` does the same when the field also has rules.

```python
from decimal import Decimal

from protean.fields.validators import RegexValidator

# Required vs optional
name: str = field(max_length=100)
# Optional (can be None)
description: str | None = field(max_length=500, default=None)

# Defaults
status: str = field(max_length=20, default="draft")

# Constraints
sku: str | None = field(unique=True, max_length=50, default=None)
price: Decimal | None = field(
    precision=19,
    scale=4,
    min_value=Decimal("0.01"),
    max_value=Decimal("999999.99"),
    default=None,
)
quantity: int | None = field(min_value=1, max_value=10000, default=None)

# Enum-like choices
status: str | None = field(
    max_length=20, choices=["draft", "published", "archived"], default=None
)

# Format validators
email: str | None = field(
    max_length=254,
    validators=[RegexValidator(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")],
    default=None,
)
```

A field annotated with an Enum class, such as `status: OrderStatus`, holds an Enum member.
Compare it with the member, as in `self.status == OrderStatus.SHIPPED`. `protean check`
reports `ENUM_COMPARED_WITH_RAW_VALUE` for a comparison with the raw value, such as
`self.status == "shipped"`, which is always false for a plain Enum.

Name a type that several fields share with a `type` statement, such as
`type CustomerId = str`. Python replaces a plain alias such as `CustomerId = str` with its
value, so the IR records no name for the field's type. `protean check` reports
`PLAIN_ALIAS_FIELD_TYPE` for a field that uses such an alias, when a module in the domain's
folder assigns it. Apart from `dict` keys, the reported alias is built only from simple types
and `list`, `set` or `dict`.

### Step 4: Choose validation layer

| Rule type | Where | How |
|-----------|-------|-----|
| Single-field constraint | `field()` parameter | `quantity: int = field(min_value=1)` |
| Format validation | Validator | `email: str = field(validators=[RegexValidator(r"...")])` or a custom validator class |
| Cross-field business rule | `@invariant.post` on aggregate | See [add-validation](../add-validation/SKILL.md) |
| State-dependent guard | Method body | `if self.status != "DRAFT": raise ...` |

**Never duplicate**: if a rule can be expressed as a field parameter, don't also add an invariant.

### Step 5: Index fields you filter on, and bound the strings you index

If a repository filters on a field, add an index led by that field so the query does not
force a full table scan:

```python
from protean import Aggregate, Index, ValueObject


class User(Aggregate, indexes=[Index("email")]):
    email: str = field(max_length=254)
    name: str | None = field(max_length=100, default=None)
```

An indexed `str` field needs a `max_length`, or `domain.init()` raises. An `auto()`
identifier on the `uuid` strategy needs none. An index over an unbounded string is unportable: the DDL fails on SQL Server, needs a prefix length on MySQL,
and is inefficient on PostgreSQL. Size the length to the field's domain.

- **`UNINDEXED_FILTER_PATH`**: a repository filter on a field with no covering index. Add
  an index led by that field (`indexes=[Index("field")]`), or leave it alone when the table
  stays small or the query is a one-off.
- **`UNBOUNDED_INDEXED_STRING`**: an aggregate field in a declared `Index` that Protean
  stores as a string or as `bytes`, with no `max_length`. The rule reads no child entity
  and no projection. Examples are an enum field with string values, a `bytes` field, and a
  field whose serializer returns `bytes`. These three take no `max_length`, so
  remove the field from the index, or declare a sized column for it in a custom database
  model. The rule skips an `auto()` field.

## Changing a list of child entities

A field such as `items: list["LineItem"] = field(default_factory=list)` works like a Python
list. Protean runs the aggregate's invariants on every change, and undoes the change when
one fails:

- `cart.items.append(item)`: add one item
- `cart.items.extend(items)`: add several items
- `cart.items.remove(item)`: remove an item. It raises `ValueError` when the list does not
  hold the item
- `next((item for item in cart.items if item.id == item_id), None)`: find one item, or `None`
- `[item for item in cart.items if item.unit_price > 50]`: find every item that matches

`insert()`, `sort()`, `reverse()` and `cart.items[0] = item` raise `NotSupportedError`.

## Setting a value object field

A value object is immutable. Its methods return a new instance, and assigning to one of
its attributes raises an error. To change the value, assign a new value object to the
field: `product.price = product.price.multiply(factor)`.

A keyword named after a column, such as `total_amount` or `total_currency`, raises
`ValidationError`. Pass the value object itself: `Order(total=Money(amount=Decimal("200.00"), currency="USD"), ...)`.

## Rewriting code that uses the old field functions

Older Protean code declares fields with functions named after their type, and changes child
lists with generated methods. Rewrite that code before you add a field beside it:

1. Run `protean upgrade --check <path>`. It lists each old field declaration and each call
   of a generated child method by file and line, with its fix, and changes no file.
2. Run `protean upgrade <path>`. It rewrites each site it can, and lists each site that it
   leaves unchanged or whose behavior changes.
3. Resolve each listed site by hand. A `str` field has no length limit until you state its
   `max_length`, so choose the length for each field the command names.
4. Run `protean upgrade --check <path>` again, then the tests.

The author resolves each site the command cannot rewrite. The command names the site and
the fix, and leaves the decision to you.

## Common mistakes

- **Wrong field type**: Use `int` for counts, `Decimal` for money and `float` for measurements, not `str`. Use `date` or `datetime` for dates.

See [references/common-mistakes.md](references/common-mistakes.md) for detailed examples.

## Complete examples

- [Simple fields](assets/add_simple_field/domain.py): Adding basic fields to an aggregate
- [Custom validator](assets/add_field_with_custom_validator/domain.py): Field with custom validation
- [Child entities](assets/add_association_fields/domain.py): One child entity, child lists, and the id of another aggregate
- [Value object field](assets/add_value_object_field/domain.py): Embedding a value object

## Detailed references

- [Field Types Guide](references/field-types.md): Comprehensive guide to all field types
- [Validation Strategies](references/validation.md): Field validation vs invariants
- [Child Entities, Value Objects and Links](references/associations.md): One child, child lists, value objects, the link to the parent, links to another aggregate
- [Common Mistakes](references/common-mistakes.md): Anti-patterns when adding fields

## Related skills

- [aggregate](../aggregate/SKILL.md): Aggregate field patterns
- [entity](../entity/SKILL.md): Entity field patterns
- [value-object](../value-object/SKILL.md): Value object definition
- [add-validation](../add-validation/SKILL.md): Choosing the right validation layer
- [custom-validator](../custom-validator/SKILL.md): Building custom field validators
- [refactor-extract-value-object](../refactor-extract-value-object/SKILL.md): When fields should become VOs

## Verify your work

- [Verify with check](../../references/verify-with-check.md): run `check` and resolve what it reports
