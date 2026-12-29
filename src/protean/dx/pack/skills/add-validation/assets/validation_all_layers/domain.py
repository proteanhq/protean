"""Apply all four validation layers to one Inventory flow.

Usage:
    # Layer 1: Field constraints validate on creation
    price = Price(amount=Decimal("29.99"), currency="USD")

    # Layer 2: VO invariant validates amount >= 0
    # Layer 3: Aggregate invariant validates stock >= reserved

    # Layer 4: Handler guard validates authorization
    domain.process(
        RestockProduct(product_id="P1", quantity=100, requested_by_role="warehouse"),
        asynchronous=False,
    )
"""

from decimal import Decimal
from enum import Enum

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    ValueObject,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain()


class Price(ValueObject):
    """A product's price in a supported currency."""

    amount: Decimal = field(precision=19, scale=4)
    currency: str = field(max_length=3, min_length=3)

    @invariant.post
    def amount_must_be_non_negative(self):
        if self.amount < 0:
            raise ValidationError({"amount": ["Price amount cannot be negative"]})

    @invariant.post
    def currency_must_be_supported(self):
        supported = {"USD", "EUR", "GBP"}
        if self.currency not in supported:
            raise ValidationError(
                {"currency": [f"Unsupported currency '{self.currency}'"]}
            )


class ProductStatus(Enum):
    ACTIVE = "ACTIVE"
    DISCONTINUED = "DISCONTINUED"


class Inventory(Aggregate):
    """The stock held for one product."""

    product_id: str = field(identifier=True, max_length=20)
    product_name: str = field(max_length=200)
    status: ProductStatus = ProductStatus.ACTIVE
    current_stock: int = field(min_value=0, default=0)
    reserved_stock: int = field(min_value=0, default=0)
    price: Price

    @invariant.post
    def reserved_cannot_exceed_current_stock(self):
        if self.reserved_stock > self.current_stock:
            raise ValidationError(
                {
                    "reserved_stock": [
                        f"Reserved ({self.reserved_stock}) cannot exceed "
                        f"current stock ({self.current_stock})"
                    ]
                }
            )

    @invariant.pre
    def cannot_modify_discontinued_product(self):
        if self.status == ProductStatus.DISCONTINUED:
            raise ValidationError({"_entity": ["Cannot modify a discontinued product"]})

    def restock(self, quantity):
        self.current_stock = self.current_stock + quantity

    def reserve(self, quantity):
        available = self.current_stock - self.reserved_stock
        if quantity > available:
            raise ValidationError(
                {"quantity": [f"Cannot reserve {quantity}; only {available} available"]}
            )
        self.reserved_stock = self.reserved_stock + quantity

    def discontinue(self):
        self.status = ProductStatus.DISCONTINUED


class RestockProduct(Command, part_of="Inventory"):
    """A request to add stock for a product."""

    product_id: str = field(max_length=36)
    quantity: int = field(min_value=1)
    requested_by_role: str = field(max_length=50)


RESTOCK_ALLOWED_ROLES = {"warehouse", "admin"}


class InventoryCommandHandler(CommandHandler, part_of=Inventory):
    """Handles the commands that change an Inventory."""

    @handle(RestockProduct)
    def handle_restock(self, command: RestockProduct):
        if command.requested_by_role not in RESTOCK_ALLOWED_ROLES:
            raise ValidationError(
                {
                    "authorization": [
                        f"Role '{command.requested_by_role}' cannot restock products"
                    ]
                }
            )

        repo = domain.repository_for(Inventory)
        inventory = repo.get(command.product_id)

        inventory.restock(command.quantity)
        repo.add(inventory)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        inv = Inventory(
            product_id="WIDGET-01",
            product_name="Blue Widget",
            price=Price(amount=Decimal("29.99"), currency="USD"),
            current_stock=50,
        )
        domain.repository_for(Inventory).add(inv)
        print(f"Created: {inv.product_name}, Stock: {inv.current_stock}")

        domain.process(
            RestockProduct(
                product_id="WIDGET-01",
                quantity=100,
                requested_by_role="warehouse",
            ),
            asynchronous=False,
        )
        updated = domain.repository_for(Inventory).get("WIDGET-01")
        print(f"Restocked: {updated.current_stock}")

        try:
            domain.process(
                RestockProduct(
                    product_id="WIDGET-01",
                    quantity=10,
                    requested_by_role="intern",
                ),
                asynchronous=False,
            )
        except ValidationError as e:
            print(f"Unauthorized: {e}")
