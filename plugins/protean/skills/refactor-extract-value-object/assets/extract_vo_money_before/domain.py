"""Store amount and currency as separate fields on the Invoice aggregate and its entity.

Invoice's methods do the money arithmetic on the bare fields.
extract_vo_money_after/domain.py shows the extraction.
"""

from decimal import Decimal

from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


class InvoiceLine(Entity, part_of="Invoice"):
    description: str = field(max_length=200)
    quantity: int = field(min_value=1)
    unit_price_amount: Decimal = field(precision=19, scale=4)
    unit_price_currency: str = field(max_length=3, default="USD")

    @property
    def line_total_amount(self) -> Decimal:
        return self.unit_price_amount * self.quantity


class Invoice(Aggregate):
    customer_id: str = field(max_length=36)
    lines: list[InvoiceLine] = field(default_factory=list)
    subtotal_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))
    subtotal_currency: str = field(max_length=3, default="USD")
    tax_amount: Decimal = field(precision=19, scale=4, default=Decimal(0))
    tax_currency: str = field(max_length=3, default="USD")
    status: str = field(max_length=20, default="DRAFT")

    def add_line(self, description: str, quantity: int, unit_price: Decimal) -> None:
        line = InvoiceLine(
            description=description,
            quantity=quantity,
            unit_price_amount=unit_price,
            unit_price_currency=self.subtotal_currency,
        )
        self.lines.append(line)
        self.subtotal_amount += unit_price * quantity

    def apply_tax(self, rate: Decimal) -> None:
        self.tax_amount = self.subtotal_amount * rate
        self.tax_currency = self.subtotal_currency

    @property
    def total_amount(self) -> Decimal:
        return self.subtotal_amount + self.tax_amount


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        invoice = Invoice(customer_id="CUST-001")
        invoice.add_line("Widget", 3, Decimal("25.00"))
        invoice.add_line("Gadget", 1, Decimal("99.99"))
        invoice.apply_tax(Decimal("0.08"))
        print(f"Subtotal: {invoice.subtotal_amount} {invoice.subtotal_currency}")
        print(f"Tax: {invoice.tax_amount} {invoice.tax_currency}")
        print(f"Total: {invoice.total_amount}")
