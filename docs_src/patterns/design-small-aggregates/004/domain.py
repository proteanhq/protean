from protean import Aggregate, Domain, Entity, invariant
from protean.fields import auto, field

domain = Domain(name="SmallAggregatesEntities")


# --8<-- [start:entities]
from protean.exceptions import ValidationError


class Order(Aggregate):
    order_id: str = auto(identifier=True)
    customer_id: str
    items: list["OrderItem"] = field(via="order_order_id", default_factory=list)
    status: str = "draft"

    def add_item(self, product_id, product_name, quantity, unit_price):
        item = OrderItem(
            product_id=product_id,
            product_name=product_name,
            quantity=quantity,
            unit_price=unit_price,
        )
        self.items.append(item)

    @invariant.post
    def order_must_have_items(self):
        if self.status != "draft" and not self.items:
            raise ValidationError({"items": ["Order must have at least one item"]})


class OrderItem(Entity, part_of=Order):
    product_id: str
    product_name: str
    quantity: int = field(min_value=1)
    unit_price: float


# --8<-- [end:entities]

domain.init()
