from protean import Aggregate, Domain

domain = Domain(name="Billing")


# --8<-- [start:aggregate]
class Invoice(Aggregate):
    subtotal: float
    tax_rate: float = 0.1
    total: float | None = None

    @classmethod
    def issue(
        cls, subtotal: float, tax_rate: float = 0.1, total: float | None = None
    ) -> "Invoice":
        if total is None:
            total = round(subtotal * (1 + tax_rate), 2)
        return cls(subtotal=subtotal, tax_rate=tax_rate, total=total)


# --8<-- [end:aggregate]

domain.init()
