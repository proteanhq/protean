from protean import Aggregate, Domain, Entity, invariant
from protean.exceptions import ValidationError
from protean.fields import HasMany, Integer, String

domain = Domain()


# --8<-- [start:attach]
class Order(Aggregate):
    max_quantity: Integer(default=10)
    items = HasMany("OrderItem")


class OrderItem(Entity, part_of=Order):
    product_name: String(max_length=100)
    quantity: Integer(default=1)

    @invariant.post
    def quantity_must_fit_the_order(self):
        if self.quantity > self.order.max_quantity:
            raise ValidationError({"quantity": ["Over the order's maximum"]})


def add_large_item(order):
    item = OrderItem(product_name="Widget", quantity=50)  # Runs the field checks
    order.add_items(item)  # Runs the invariant, which raises


# --8<-- [end:attach]

domain.init()
