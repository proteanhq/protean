# ENUM_COMPARED_WITH_RAW_VALUE

|              |                                |
| ------------ | ------------------------------ |
| **Code**     | `ENUM_COMPARED_WITH_RAW_VALUE` |
| **Category** | `aggregate_design`             |
| **Level**    | `warning`                      |

## What it flags

The rule flags a method that compares an Enum field with a raw value. A field annotated with an Enum class, such as `status: OrderStatus`, holds an `OrderStatus` member. A test such as `self.status == "shipped"` compares that member with a text. A plain Enum member never equals its value, so the test is always false.

The rule reads `==` and `!=` with the field on either side, and `in` and `not in` with the field on the left. The other operand is one of these:

- a text or `int` literal, such as `"shipped"`, `2` or `-1`.
- a `<Enum>.<MEMBER>.value` expression, such as `OrderStatus.SHIPPED.value`.
- a list, tuple or set literal that holds at least one of the above, for `in` and `not in`.

The rule reports one finding for each comparison. A chain such as `"draft" == self.status == "shipped"` gives one finding for each adjacent pair. The message names the member that holds each value, such as `OrderStatus.SHIPPED` for `"shipped"`. For a value that no member holds, the message says so and lists the members of the Enum.

The finding's suggestion rewrites the comparison with the members. The rule gives it only when a member holds every value and the rule reads every item of the list, tuple or set. Otherwise the suggestion states the general fix. The suggestion names the Enum as its own module defines it, such as `OrderStatus`, or `Shelving.Shelf` for an Enum nested in a class. It uses that name even where the module that compares the field imports the Enum under another name.

The rule reports a `StrEnum` or `IntEnum` field too. Such a member does equal its value, so the comparison works. The rule still reports it, so that every Enum field is compared in one form.

## Scope and limits

The rule checks a field read through `self` in the element's own methods, including a field the element inherits. The rule reads the field's type from the element class. It skips these cases and reports nothing for them:

- A comparison through a local variable, a constructor's result or a call's result, such as `order.status == "shipped"` in a command handler. Static analysis gives a local variable no type.
- `self.status.value == "shipped"`. This test compares the stored value with a text and works as written.
- A field declared with `Status(OrderStatus)` or `String(choices=OrderStatus)`. Such a field holds text.
- A `<Name>.<MEMBER>.value` expression whose `<Name>.<MEMBER>` resolves to no Enum member in an imported module, or to a member whose value is no text or `int`.
- A `<Name>.<MEMBER>.value` expression whose `<Name>` is a parameter of the method or a name the method assigns.
- A comparison where the method rebinds `self`, such as `[self.status == "shipped" for self in others]`.
- A comparison in a method whose `self` is not the element instance, such as a static method with a parameter named `self`.
- An element with no fields, such as a command handler or a repository, and a name that is no field, such as a property.
- A comparison inside a nested function or a lambda.
- A comparison in a method the element inherits from a mixin or another class that is not registered with the domain.

A text never equals an `int`, so `"2"` matches no member of an Enum whose values are `int`.

## Example

Flagged. The method compares the `status` field with a text:

```
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import Identifier

domain = Domain(name="app")


class OrderStatus(Enum):
    DRAFT = "draft"
    SHIPPED = "shipped"


class Order(Aggregate):
    order_id = Identifier(identifier=True)
    status: OrderStatus = OrderStatus.DRAFT

    def is_shipped(self) -> bool:
        # `status` holds an OrderStatus member, which never equals the text
        # "shipped" -> ENUM_COMPARED_WITH_RAW_VALUE
        return self.status == "shipped"
```

`protean check` reports:

```
Method `is_shipped` of `Order` compares Enum field `status` with a raw value (line 22), and the field holds a member of `OrderStatus`: `"shipped"` is the value of `OrderStatus.SHIPPED`.
```

Compliant. The method compares the field with the member:

```
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import Identifier

domain = Domain(name="app")


class OrderStatus(Enum):
    DRAFT = "draft"
    SHIPPED = "shipped"


class Order(Aggregate):
    order_id = Identifier(identifier=True)
    status: OrderStatus = OrderStatus.DRAFT

    def is_shipped(self) -> bool:
        return self.status == OrderStatus.SHIPPED
```

## How to fix

- Compare the field with the member the message names, such as `self.status == OrderStatus.SHIPPED`.
- When no member holds the value, add the member to the Enum or correct the value.

## Suppressing

Suppress the rule for one element with `suppress_checks`:

```
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import Identifier

domain = Domain(name="app")


class OrderStatus(Enum):
    DRAFT = "draft"
    SHIPPED = "shipped"


class Order(Aggregate, suppress_checks=["ENUM_COMPARED_WITH_RAW_VALUE"]):
    order_id = Identifier(identifier=True)
    status: OrderStatus = OrderStatus.DRAFT

    def is_shipped(self) -> bool:
        return self.status == "shipped"
```

Or allow a fixed number of existing findings with the `[lint]` table:

```
[lint.suppressions]
ENUM_COMPARED_WITH_RAW_VALUE = 5   # allow the first 5 findings, fail on the 6th
```
