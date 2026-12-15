from protean import Aggregate, Domain
from protean.fields import Float

domain = Domain(name="Billing")


# --8<-- [start:aggregate]
class Invoice(Aggregate):
    subtotal: Float(required=True)
    tax_rate: Float(default=0.1)
    total: Float()

    @classmethod
    def issue(
        cls, subtotal: float, tax_rate: float = 0.1, total: float | None = None
    ) -> "Invoice":
        if total is None:
            total = round(subtotal * (1 + tax_rate), 2)
        return cls(subtotal=subtotal, tax_rate=tax_rate, total=total)


# --8<-- [end:aggregate]

domain.init()
