"""Apply all four validation layers to one Inventory flow.

Usage:
    # Layer 1: Field constraints validate on creation
    price = Price(amount=D("29.99"), currency="USD")

    # Layer 2: VO invariant validates amount >= 0
    # Layer 3: Aggregate invariant validates stock >= reserved

    # Layer 4: Handler guard validates authorization
    domain.process(
        RestockProduct(product_id="P1", quantity=100, requested_by_role="warehouse"),
        asynchronous=False,
    )
"""

from decimal import Decimal as D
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
from protean.fields import Decimal, Integer, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain()


class Price(ValueObject):
    """A product's price in a supported currency."""

    amount: Decimal(precision=19, scale=4, required=True)
    currency: String(max_length=3, min_length=3, required=True)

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

    product_id: String(required=True, max_length=20, identifier=True)
    product_name: String(required=True, max_length=200)
    status: String(max_length=15, choices=ProductStatus, default="ACTIVE")
    current_stock: Integer(default=0, min_value=0)
    reserved_stock: Integer(default=0, min_value=0)
    price = ValueObjectField(Price, required=True)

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
        if self.status == ProductStatus.DISCONTINUED.value:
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
        self.status = ProductStatus.DISCONTINUED.value


class RestockProduct(Command, part_of="Inventory"):
    """A request to add stock for a product."""

    product_id: String(required=True)
    quantity: Integer(required=True, min_value=1)
    requested_by_role: String(required=True)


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
            price=Price(amount=D("29.99"), currency="USD"),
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
