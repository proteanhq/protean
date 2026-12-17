"""Embed Money and Dimensions value objects in entities of Order and Invoice.

Usage:
    python value_object_in_entity/domain.py
"""

from decimal import Decimal as D

from protean import Aggregate, Domain, Entity, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import Decimal, Float, HasMany, Identifier, Integer, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class Money(ValueObject):
    """An amount of money in one currency."""

    currency: String(max_length=3, default="USD")
    amount: Decimal(precision=19, scale=4, default=0)

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError("Cannot add different currencies")
        return Money(currency=self.currency, amount=self.amount + other.amount)

    def multiply(self, factor: int) -> "Money":
        return Money(currency=self.currency, amount=self.amount * factor)


class Dimensions(ValueObject):
    """The size and weight of a product."""

    length: Float(required=True)  # in cm
    width: Float(required=True)  # in cm
    height: Float(required=True)  # in cm
    weight: Float(required=True)  # in kg

    @property
    def volume(self) -> float:
        return self.length * self.width * self.height


class LineItem(Entity, part_of="Order"):
    """One product line on an order."""

    product_id: String(required=True, max_length=50)
    product_name: String(required=True, max_length=100)
    quantity: Integer(required=True, min_value=1)

    unit_price = ValueObjectField(Money, required=True)
    dimensions = ValueObjectField(Dimensions)

    @property
    def line_total(self) -> Money:
        return self.unit_price.multiply(self.quantity)

    @property
    def total_volume(self) -> float:
        if self.dimensions:
            return self.dimensions.volume * self.quantity
        return 0.0


class InvoiceLine(Entity, part_of="Invoice"):
    """One billed item on an invoice."""

    description: String(required=True, max_length=200)
    quantity: Integer(required=True, min_value=1)
    unit_price = ValueObjectField(Money, required=True)
    discount = ValueObjectField(Money)

    @invariant.post
    def discount_currency_matches_unit_price(self):
        if (
            self.discount
            and self.unit_price
            and self.discount.currency != self.unit_price.currency
        ):
            raise ValidationError(
                {"discount": ["Discount currency must match unit price currency"]}
            )

    @property
    def subtotal(self) -> Money:
        return self.unit_price.multiply(self.quantity)

    @property
    def total(self) -> Money:
        subtotal = self.subtotal
        if self.discount:
            # Currency matching is guaranteed by invariant
            return Money(
                currency=subtotal.currency,
                amount=subtotal.amount - self.discount.amount,
            )
        return subtotal


class Order(Aggregate):
    """A customer's request to buy products."""

    order_number: String(required=True, max_length=20, identifier=True)
    customer_id: Identifier(required=True)
    line_items = HasMany(LineItem)

    @property
    def order_total(self) -> Money:
        if not self.line_items:
            return Money(currency="USD", amount=D("0"))

        total = self.line_items[0].line_total
        for item in self.line_items[1:]:
            total = total.add(item.line_total)

        return total

    @property
    def total_volume(self) -> float:
        return sum(item.total_volume for item in self.line_items)

    @property
    def item_count(self) -> int:
        return sum(item.quantity for item in self.line_items)

    def total(self) -> Money:
        return self.order_total


class Invoice(Aggregate):
    """A bill sent to a customer."""

    invoice_number: String(required=True, max_length=20, identifier=True)
    customer_id: Identifier(required=True)
    invoice_lines = HasMany(InvoiceLine)

    @property
    def invoice_total(self) -> Money:
        if not self.invoice_lines:
            return Money(currency="USD", amount=D("0"))

        total = self.invoice_lines[0].total
        for line in self.invoice_lines[1:]:
            total = total.add(line.total)

        return total

    def total(self) -> Money:
        return self.invoice_total


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        order = Order(order_number="ORD-001", customer_id="CUST-123")

        order.add_line_items(
            LineItem(
                product_id="PROD-001",
                product_name="Laptop",
                quantity=2,
                unit_price=Money(currency="USD", amount=D("1200.00")),
                dimensions=Dimensions(length=35.0, width=25.0, height=2.0, weight=2.5),
            )
        )

        order.add_line_items(
            LineItem(
                product_id="PROD-002",
                product_name="Mouse",
                quantity=3,
                unit_price=Money(currency="USD", amount=D("25.00")),
                dimensions=Dimensions(length=10.0, width=6.0, height=4.0, weight=0.1),
            )
        )

        print(f"Order: {order.order_number}")
        print(f"Customer: {order.customer_id}")
        print("\n--- Line Items ---")

        for item in order.line_items:
            print(f"  {item.product_name}:")
            print(f"    Quantity: {item.quantity}")
            print(
                f"    Unit Price: {item.unit_price.currency} {item.unit_price.amount}"
            )
            print(
                f"    Line Total: {item.line_total.currency} {item.line_total.amount}"
            )
            if item.dimensions:
                print(
                    f"    Dimensions: {item.dimensions.length}x{item.dimensions.width}x{item.dimensions.height} cm"
                )
                print(f"    Volume per unit: {item.dimensions.volume:.2f} cm³")
                print(f"    Total volume: {item.total_volume:.2f} cm³")

        order_total = order.total()
        order_volume = order.total_volume
        print(f"\nOrder Total: {order_total.currency} {order_total.amount}")
        print(f"Total Volume: {order_volume:.2f} cm³")

        print("\n--- Alternative Initialization ---")
        order2 = Order(order_number="ORD-002", customer_id="CUST-456")

        order2.add_line_items(
            LineItem(
                product_id="PROD-003",
                product_name="Keyboard",
                quantity=1,
                unit_price_currency="USD",
                unit_price_amount=D("75.00"),
                dimensions_length=45.0,
                dimensions_width=15.0,
                dimensions_height=3.0,
                dimensions_weight=0.8,
            )
        )

        item = order2.line_items[0]
        print(f"Item: {item.product_name}")
        print(f"Price: {item.unit_price.currency} {item.unit_price.amount}")
        print(f"Volume: {item.dimensions.volume:.2f} cm³")

        print("\n--- Invoice Example ---")
        invoice = Invoice(invoice_number="INV-001", customer_id="CUST-123")

        invoice.add_invoice_lines(
            InvoiceLine(
                description="Consulting Services - 10 hours",
                quantity=10,
                unit_price=Money(currency="USD", amount=D("150.00")),
                discount=Money(currency="USD", amount=D("100.00")),
            )
        )

        invoice.add_invoice_lines(
            InvoiceLine(
                description="Software License",
                quantity=1,
                unit_price=Money(currency="USD", amount=D("500.00")),
            )
        )

        print(f"Invoice: {invoice.invoice_number}")
        print("\n--- Invoice Lines ---")

        for line in invoice.invoice_lines:
            print(f"  {line.description}:")
            print(f"    Quantity: {line.quantity}")
            print(
                f"    Unit Price: {line.unit_price.currency} {line.unit_price.amount}"
            )
            print(f"    Subtotal: {line.subtotal.currency} {line.subtotal.amount}")
            if line.discount:
                print(f"    Discount: {line.discount.currency} {line.discount.amount}")
            print(f"    Total: {line.total.currency} {line.total.amount}")

        invoice_total = invoice.total()
        print(f"\nInvoice Total: {invoice_total.currency} {invoice_total.amount}")
