"""Store amount and currency as separate fields on the Invoice aggregate and its entity.

Invoice's methods do the money arithmetic on the bare fields.
extract_vo_money_after/domain.py shows the extraction.
"""

from decimal import Decimal as D

from protean import Aggregate, Domain, Entity
from protean.fields import Decimal, HasMany, Integer, String

domain = Domain()


class InvoiceLine(Entity, part_of="Invoice"):
    description = String(required=True, max_length=200)
    quantity = Integer(required=True, min_value=1)
    unit_price_amount = Decimal(precision=19, scale=4, required=True)
    unit_price_currency = String(default="USD")

    @property
    def line_total_amount(self) -> D:
        return self.unit_price_amount * self.quantity


class Invoice(Aggregate):
    customer_id = String(required=True)
    lines = HasMany(InvoiceLine)
    subtotal_amount = Decimal(precision=19, scale=4, default=D(0))
    subtotal_currency = String(default="USD")
    tax_amount = Decimal(precision=19, scale=4, default=D(0))
    tax_currency = String(default="USD")
    status = String(default="DRAFT")

    def add_line(self, description: str, quantity: int, unit_price: D) -> None:
        line = InvoiceLine(
            description=description,
            quantity=quantity,
            unit_price_amount=unit_price,
            unit_price_currency=self.subtotal_currency,
        )
        self.add_lines(line)
        self.subtotal_amount += unit_price * quantity

    def apply_tax(self, rate: D) -> None:
        self.tax_amount = self.subtotal_amount * rate
        self.tax_currency = self.subtotal_currency

    @property
    def total_amount(self) -> D:
        return self.subtotal_amount + self.tax_amount


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        invoice = Invoice(customer_id="CUST-001")
        invoice.add_line("Widget", 3, D("25.00"))
        invoice.add_line("Gadget", 1, D("99.99"))
        invoice.apply_tax(D("0.08"))
        print(f"Subtotal: {invoice.subtotal_amount} {invoice.subtotal_currency}")
        print(f"Tax: {invoice.tax_amount} {invoice.tax_currency}")
        print(f"Total: {invoice.total_amount}")
