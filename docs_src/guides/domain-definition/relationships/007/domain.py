from protean import Aggregate, Domain, Entity, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain(name="Ordering")


# --8<-- [start:aggregate]
class Order(Aggregate):
    items: list["OrderItem"]

    @invariant.post
    def each_product_appears_once(self):
        names = [item.product_name for item in self.items]
        if len(names) != len(set(names)):
            raise ValidationError({"items": ["Each product appears once"]})


class OrderItem(Entity, part_of=Order):
    product_name: str = field(max_length=100)


# --8<-- [end:aggregate]

domain.init()
