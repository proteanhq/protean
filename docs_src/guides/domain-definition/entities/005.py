from protean import Domain
from protean.fields import Decimal, HasMany, Integer, String

domain = Domain()


@domain.aggregate
class Order:
    number: String(max_length=20)
    items = HasMany("OrderItem")


# --8<-- [start:factory]
import decimal


@domain.entity(part_of=Order)
class OrderItem:
    product_name: String(max_length=100)
    quantity: Integer(default=1)
    unit_price: Decimal(precision=19, scale=4)
    line_total: Decimal(precision=19, scale=4)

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
