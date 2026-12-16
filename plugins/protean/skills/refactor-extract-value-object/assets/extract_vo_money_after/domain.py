"""Replace each amount and currency pair with a Money value object.

Invoice and InvoiceLine compute with Money values in place of bare decimals. The
version before extraction is in extract_vo_money_before/domain.py.
"""

from decimal import Decimal as D

from protean import Aggregate, Domain, Entity, ValueObject, invariant
from protean.fields import Decimal, HasMany, Integer, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class Money(ValueObject):
    """A monetary amount in one currency."""

    amount = Decimal(precision=19, scale=4, required=True)
    currency = String(max_length=3, default="USD")

    @invariant.post
    def amount_must_be_non_negative(self):
        if self.amount is not None and self.amount < 0:
            from protean.exceptions import ValidationError

            raise ValidationError({"amount": ["Amount cannot be negative"]})

    def add(self, other: "Money") -> "Money":
        if self.currency != other.currency:
            raise ValueError(f"Cannot add {self.currency} and {other.currency}")
        return Money(amount=self.amount + other.amount, currency=self.currency)

    def multiply(self, factor: int | D) -> "Money":
        return Money(
            amount=(self.amount * factor).quantize(D("0.0001")),
            currency=self.currency,
        )


class InvoiceLine(Entity, part_of="Invoice"):
    description = String(required=True, max_length=200)
    quantity = Integer(required=True, min_value=1)
    unit_price = ValueObjectField(Money, required=True)

    @property
    def line_total(self) -> Money:
        return self.unit_price.multiply(self.quantity)


class Invoice(Aggregate):
    customer_id = String(required=True)
    lines = HasMany(InvoiceLine)
    subtotal = ValueObjectField(Money)
    tax = ValueObjectField(Money)
    status = String(default="DRAFT")

    def add_line(self, description: str, quantity: int, unit_price: Money) -> None:
        line = InvoiceLine(
            description=description,
            quantity=quantity,
            unit_price=unit_price,
        )
        self.add_lines(line)

        line_total = unit_price.multiply(quantity)
        if self.subtotal:
            self.subtotal = self.subtotal.add(line_total)
        else:
            self.subtotal = line_total

    def apply_tax(self, rate: D) -> None:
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
        invoice.add_line("Widget", 3, Money(amount=D("25.00")))
        invoice.add_line("Gadget", 1, Money(amount=D("99.99")))
        invoice.apply_tax(D("0.08"))
        print(f"Subtotal: {invoice.subtotal.amount} {invoice.subtotal.currency}")
        print(f"Tax: {invoice.tax.amount} {invoice.tax.currency}")
        print(f"Total: {invoice.total.amount}")
