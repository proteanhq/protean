from protean import (
    Aggregate,
    ApplicationService,
    Domain,
    Entity,
    Event,
    UnitOfWork,
    current_domain,
)
from protean.fields import auto, field

domain = Domain(name="OptimisticConcurrencySharedCart")

MAX_RETRIES = 3


# --8<-- [start:aggregate]
from protean.exceptions import ValidationError


class CartItem(Entity, part_of="SharedCart"):
    product_id: str
    quantity: int = field(min_value=1)


type SharedCartId = str


class SharedCart(Aggregate):
    cart_id: SharedCartId = auto(identifier=True)
    team_id: str
    items: list[CartItem] = field(via="shared_cart_cart_id", default_factory=list)
    max_items: int = 50

    def add_item(self, product_id: str, quantity: int) -> None:
        """Add an item to the shared cart."""
        # Check if item already exists and update quantity
        for item in self.items:
            if item.product_id == product_id:
                item.quantity += quantity
                self.raise_(
                    CartItemUpdated(
                        cart_id=self.cart_id,
                        product_id=product_id,
                        new_quantity=item.quantity,
                    )
                )
                return

        if len(self.items) >= self.max_items:
            raise ValidationError(
                {"items": [f"Cart cannot exceed {self.max_items} items"]}
            )

        self.items.append(
            CartItem(
                product_id=product_id,
                quantity=quantity,
            )
        )
        self.raise_(
            CartItemAdded(
                cart_id=self.cart_id,
                product_id=product_id,
                quantity=quantity,
            )
        )


class CartItemAdded(Event, part_of=SharedCart):
    cart_id: SharedCartId
    product_id: str
    quantity: int


class CartItemUpdated(Event, part_of=SharedCart):
    cart_id: SharedCartId
    product_id: str
    new_quantity: int


# --8<-- [end:aggregate]


# --8<-- [start:service]
from protean.exceptions import ExpectedVersionError


class SharedCartService(ApplicationService, part_of=SharedCart):
    def add_item(self, cart_id: str, product_id: str, quantity: int) -> SharedCart:
        attempt = 1
        while True:
            try:
                # Each attempt loads the latest version in a fresh
                # transaction. The conflict surfaces when it commits.
                with UnitOfWork():
                    repo = current_domain.repository_for(SharedCart)
                    cart = repo.get(cart_id)

                    # Check if the operation still makes sense
                    # on the latest version
                    is_new = all(i.product_id != product_id for i in cart.items)
                    if is_new and len(cart.items) >= cart.max_items:
                        raise ValidationError(
                            {"items": ["Cart is full. Remove items first."]}
                        )

                    cart.add_item(product_id, quantity)
                    repo.add(cart)
                return cart
            except ExpectedVersionError:
                if attempt == MAX_RETRIES:
                    raise
                # Reload and re-evaluate on the next attempt
                attempt += 1


# --8<-- [end:service]

domain.init()
