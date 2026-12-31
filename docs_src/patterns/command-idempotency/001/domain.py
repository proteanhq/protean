# --8<-- [start:config]
import os

from protean import Aggregate, Command, CommandHandler, Domain

domain = Domain(name="Carts")

# Without a Redis URL the idempotency store is off: Layers 1 and 2 do nothing.
domain.config["idempotency"]["redis_url"] = os.environ.get("REDIS_URL")
domain.config["idempotency"]["ttl"] = 86400
domain.config["idempotency"]["error_ttl"] = 60
# --8<-- [end:config]

from protean import handle
from protean.fields import auto, field
from protean.utils.globals import current_domain

type CartId = str


class Cart(Aggregate):
    cart_id: CartId = auto(identifier=True)
    product_id: str | None = None
    quantity: int = 0


class AddItemToCart(Command, part_of=Cart):
    cart_id: CartId = field(identifier=True)
    product_id: str
    quantity: int


class CartCommandHandler(CommandHandler, part_of=Cart):
    @handle(AddItemToCart)
    def add_item(self, command: AddItemToCart) -> int:
        # Additive on purpose, with no guard of its own: only the
        # idempotency store stands between a retry and a doubled quantity.
        repo = current_domain.repository_for(Cart)
        cart = repo.get(command.cart_id)
        cart.product_id = command.product_id
        cart.quantity += command.quantity
        repo.add(cart)
        return cart.quantity


domain.init()
