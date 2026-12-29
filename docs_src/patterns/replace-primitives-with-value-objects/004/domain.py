from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain(name="PrimitiveProduct")


# --8<-- [start:product]
class Product(Aggregate):
    product_id: str = auto(identifier=True)
    name: str
    price_amount: float
    price_currency: str = field(max_length=3)
    cost_amount: float
    cost_currency: str = field(max_length=3)


# --8<-- [end:product]

domain.init()
