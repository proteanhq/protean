"""Replace each amount and currency pair with a Money value object.

Invoice and InvoiceLine compute with Money values in place of bare decimals. The
version before extraction is in extract_vo_money_before/domain.py.
"""

from decimal import Decimal

from protean import Aggregate, Domain, Entity, ValueObject, invariant
from protean.fields import field

domain = Domain()


class Money(ValueObject):
    """A monetary amount in one currency."""

    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, default="USD")

    @invariant.post
    def amount_must_be_non_negative(self):
        if self.amount is not None and self.amount < 0:
            from protean.exceptions import ValidationError

            raise ValidationError({"amount": ["Amount cannot be negative"]})

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(f"Cannot add {self.currency} and {other.currency}")
        return Money(amount=self.amount + other.amount, currency=self.currency)

    def multiply(self, factor: int | Decimal) -> "Money":
        return Money(
            amount=(self.amount * factor).quantize(Decimal("0.0001")),
            currency=self.currency,
        )


class InvoiceLine(Entity, part_of="Invoice"):
    description: str = field(max_length=200)
    quantity: int = field(min_value=1)
    unit_price: Money

    @property
    def line_total(self) -> Money:
        return self.unit_price.multiply(self.quantity)


class Invoice(Aggregate):
    customer_id: str = field(max_length=36)
    lines: list[InvoiceLine] = field(default_factory=list)
    subtotal: Money | None = None
    tax: Money | None = None
    status: str = field(max_length=20, default="DRAFT")

    def add_line(self, description: str, quantity: int, unit_price: Money) -> None:
        line = InvoiceLine(
            description=description,
            quantity=quantity,
            unit_price=unit_price,
        )
        self.lines.append(line)

        line_total = unit_price.multiply(quantity)
        if self.subtotal:
            self.subtotal = self.subtotal.add(line_total)
        else:
            self.subtotal = line_total

    def apply_tax(self, rate: Decimal) -> None:
        if self.subtotal:
            self.tax = self.subtotal.multiply(rate)

    @property
    def total(self) -> Money | None:
        if self.subtotal and self.tax:
            return self.subtotal.add(self.tax)
        return self.subtotal


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        invoice = Invoice(customer_id="CUST-001")
        invoice.add_line("Widget", 3, Money(amount=Decimal("25.00")))
        invoice.add_line("Gadget", 1, Money(amount=Decimal("99.99")))
        invoice.apply_tax(Decimal("0.08"))
        print(f"Subtotal: {invoice.subtotal.amount} {invoice.subtotal.currency}")
        print(f"Tax: {invoice.tax.amount} {invoice.tax.currency}")
        print(f"Total: {invoice.total.amount}")
