from protean import Aggregate, Domain, Entity
from protean.fields import field

domain = Domain()


class Order(Aggregate):
    number: str | None = field(max_length=20, default=None)
    items: list["OrderItem"] = field(default_factory=list)


# --8<-- [start:factory]
import decimal


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int = 1
    unit_price: decimal.Decimal | None = field(precision=19, scale=4, default=None)
    line_total: decimal.Decimal | None = field(precision=19, scale=4, default=None)

    @classmethod
    def for_product(
        cls,
        product_name: str,
        unit_price: decimal.Decimal,
        quantity: int = 1,
        line_total: decimal.Decimal | None = None,
    ) -> "OrderItem":
        if line_total is None:
            line_total = quantity * unit_price
        return cls(
            product_name=product_name,
            quantity=quantity,
            unit_price=unit_price,
            line_total=line_total,
        )


# --8<-- [end:factory]

domain.init()
