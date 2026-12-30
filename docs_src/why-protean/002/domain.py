from protean import Aggregate, Domain, Entity, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


# --8<-- [start:always_valid]
class Order(Aggregate):
    customer_id: str
    status: str = field(max_length=20, default="draft")
    items: list["OrderItem"] = field(default_factory=list)

    @invariant.post
    def must_have_items_when_placed(self):
        if self.status != "draft" and not self.items:
            raise ValidationError({"items": ["Order must have at least one item"]})


class OrderItem(Entity, part_of=Order):
    product_id: str
    quantity: int = field(min_value=1, default=1)


# --8<-- [end:always_valid]

domain.init()
