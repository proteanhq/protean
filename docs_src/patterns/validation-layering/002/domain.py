# --8<-- [start:product]
from protean import Aggregate, Domain
from protean.fields import auto, field

domain = Domain(name="ValidationLayeringFields")


class Product(Aggregate):
    product_id: str = auto(identifier=True)
    name: str = field(max_length=200)
    sku: str = field(max_length=20)
    price: float = field(min_value=0.0)
    weight_kg: float | None = field(min_value=0.0, default=None)
    stock_count: int = field(min_value=0, default=0)
    status: str = field(choices=["draft", "active", "discontinued"], default="draft")


# --8<-- [end:product]

domain.init()
