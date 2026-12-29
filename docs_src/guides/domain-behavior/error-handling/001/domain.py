from protean import Aggregate, Domain, Entity, invariant
from protean.fields import field

domain = Domain()


# --8<-- [start:invariant]
from protean.exceptions import ValidationError


class Order(Aggregate):
    customer_id: str
    items: list["OrderItem"] = field(default_factory=list)
    status: str = "draft"

    @invariant.post
    def must_have_items(self):
        if not self.items:
            raise ValidationError({"_entity": ["Order must contain at least one item"]})


class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int = field(min_value=1, default=1)
    price: float = field(min_value=0.0, default=0.0)


# --8<-- [end:invariant]

domain.init()
