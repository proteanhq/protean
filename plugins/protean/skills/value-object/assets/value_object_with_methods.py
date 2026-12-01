"""Give a Money value object operations that return new instances.

Usage:
    python value_object_with_methods.py
"""

from decimal import ROUND_HALF_EVEN
from decimal import Decimal as D

from protean import Domain
from protean.fields import Decimal, HasMany, Identifier, Integer, String, ValueObject

domain = Domain()


@domain.value_object
class Money:
    """An amount of money in one currency."""

    currency: String(max_length=3, required=True)
    amount: Decimal(precision=19, scale=4, required=True)

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(
                f"Cannot add different currencies: {self.currency} and {other.currency}"
            )
        return Money(currency=self.currency, amount=self.amount + other.amount)

    def subtract(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(
                f"Cannot subtract different currencies: {self.currency} and {other.currency}"
            )
        return Money(currency=self.currency, amount=self.amount - other.amount)

    def multiply(self, factor: int | D) -> "Money":
        amount = (self.amount * factor).quantize(D("0.0001"), rounding=ROUND_HALF_EVEN)
        return Money(currency=self.currency, amount=amount)

    @property
    def is_positive(self) -> bool:
        return self.amount > 0

    @property
    def is_zero(self) -> bool:
        return self.amount == 0


@domain.entity(part_of="Order")
class LineItem:
    """One product line on an order."""

    product_id: String(required=True, max_length=50)
    quantity: Integer(required=True, min_value=1)
    unit_price = ValueObject(Money, required=True)

    @property
    def total(self) -> Money:
        return self.unit_price.multiply(self.quantity)


@domain.aggregate
class Order:
    """A customer's request to buy products."""

    order_number: String(required=True, max_length=50, identifier=True)
    customer_id: Identifier(required=True)
    line_items = HasMany(LineItem)

    @property
    def order_total(self) -> Money:
        if not self.line_items:
            return Money(currency="USD", amount=D("0"))

        total = self.line_items[0].total
        for item in self.line_items[1:]:
            total = total.add(item.total)

        return total


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        price1 = Money(currency="USD", amount=D("10.00"))
        price2 = Money(currency="USD", amount=D("20.00"))

        print(f"Price 1: {price1.currency} {price1.amount}")
        print(f"Price 2: {price2.currency} {price2.amount}")

        total = price1.add(price2)
        print(f"Total: {total.currency} {total.amount}")

        difference = price2.subtract(price1)
        print(f"Difference: {difference.currency} {difference.amount}")

        doubled = price1.multiply(2)
        print(f"Doubled: {doubled.currency} {doubled.amount}")

        print(f"Is positive: {price1.is_positive}")
        zero_money = Money(currency="USD", amount=D("0.00"))
        print(f"Zero money is zero: {zero_money.is_zero}")

        euro_price = Money(currency="EUR", amount=D("10.00"))
        try:
            price1.add(euro_price)
        except ValueError as e:
            print(f"\nCurrency mismatch prevented: {e}")

        print("\n--- Line Item Example ---")
        item1 = LineItem(
            product_id="PROD-001",
            quantity=3,
            unit_price=Money(currency="USD", amount=D("15.50")),
        )
        item2 = LineItem(
            product_id="PROD-002",
            quantity=2,
            unit_price=Money(currency="USD", amount=D("25.00")),
        )

        print(f"Item 1 total: {item1.total.currency} {item1.total.amount}")
        print(f"Item 2 total: {item2.total.currency} {item2.total.amount}")

        order = Order(order_number="ORD-001", customer_id="CUST-123")
        order.add_line_items([item1, item2])
        order_total = order.order_total
        print(f"Order total: {order_total.currency} {order_total.amount}")
