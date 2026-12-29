"""An Order aggregate with line items and a Money value object."""

from decimal import Decimal

from protean import Aggregate, Domain, Entity, Event, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class Money(ValueObject):
    """An amount of money in one currency."""

    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(f"Cannot add {self.currency} and {other.currency}")
        return Money(amount=self.amount + other.amount, currency=self.currency)


class OrderPlaced(Event, part_of="Order"):
    """An order was placed."""

    order_id: str
    customer_id: str = field(max_length=36)
    item_count: int
    total_amount: Decimal = field(precision=19, scale=4)


class OrderCancelled(Event, part_of="Order"):
    """An order was cancelled."""

    order_id: str
    reason: str = field(max_length=200)


class LineItem(Entity, part_of="Order"):
    """A product line in an order."""

    product_id: str = field(max_length=50)
    quantity: int = field(min_value=1)
    unit_price: Money

    @property
    def subtotal(self) -> Decimal:
        return self.quantity * self.unit_price.amount


class Order(Aggregate):
    """A customer's request to buy products."""

    customer_id: str = field(max_length=50)
    status: str = field(max_length=20, default="draft")
    line_items: list[LineItem] = field(default_factory=list)

    @invariant.post
    def must_have_items_when_placed(self):
        if self.status == "placed" and not self.line_items:
            raise ValidationError(
                {"_entity": ["Order must have at least one item to be placed"]}
            )

    @classmethod
    def create(cls, customer_id, items=None):
        order = cls(customer_id=customer_id)
        if items:
            order.line_items.extend(items)
        return order

    def add_item(self, product_id, quantity, unit_price):
        item = LineItem(
            product_id=product_id,
            quantity=quantity,
            unit_price=Money(amount=unit_price),
        )
        self.line_items.append(item)
        return item

    def remove_item(self, product_id):
        item = next((i for i in self.line_items if i.product_id == product_id), None)
        if item is None:
            raise ValueError(f"No item with product_id '{product_id}'")
        self.line_items.remove(item)

    @property
    def total(self) -> Decimal:
        if not self.line_items:
            return 0.0
        return sum(item.subtotal for item in self.line_items)

    def place(self):
        if self.status != "draft":
            raise ValueError(f"Cannot place order in '{self.status}' status")
        self.status = "placed"
        self.raise_(
            OrderPlaced(
                order_id=self.id,
                customer_id=self.customer_id,
                item_count=len(self.line_items),
                total_amount=self.total,
            )
        )

    def cancel(self, reason):
        if self.status != "placed":
            raise ValueError(f"Cannot cancel order in '{self.status}' status")
        self.status = "cancelled"
        self.raise_(
            OrderCancelled(
                order_id=self.id,
                reason=reason,
            )
        )
