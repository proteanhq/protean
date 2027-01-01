from protean import Aggregate, Domain, Entity, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


# --8<-- [start:attach]
class Cart(Aggregate):
    max_quantity: int = 10
    items: list["CartItem"] = field(default_factory=list)


class CartItem(Entity, part_of=Cart):
    product_name: str | None = field(max_length=100, default=None)
    quantity: int = 1

    @invariant.post
    def quantity_must_fit_the_cart(self):
        if self.quantity > self.cart.max_quantity:  # type: ignore[attr-defined]  # pyright: ignore[reportAttributeAccessIssue]
            raise ValidationError({"quantity": ["Over the cart's maximum"]})


def add_large_item(cart):
    item = CartItem(product_name="Widget", quantity=50)  # Runs the field checks
    cart.items.append(item)  # Runs the invariant, which raises


# --8<-- [end:attach]

domain.init()
