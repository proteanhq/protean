from protean import Aggregate, Domain, Entity, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


# --8<-- [start:attach]
class Order(Aggregate):
    max_quantity: int = 10
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int = 1

    @invariant.post
    def quantity_must_fit_the_order(self):
        if self.quantity > self.order.max_quantity:
            raise ValidationError({"quantity": ["Over the order's maximum"]})


def add_large_item(order):
    item = OrderItem(product_name="Widget", quantity=50)  # Runs the field checks
    order.items.append(item)  # Runs the invariant, which raises


# --8<-- [end:attach]

domain.init()
