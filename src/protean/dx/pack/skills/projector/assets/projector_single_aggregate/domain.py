"""Keep a ProductInventory projection up to date from Product events.

Usage:
    product = Product.create(name="Laptop", stock_quantity=50)
    domain.repository_for(Product).add(product)
    # ProductInventoryProjector creates the matching ProductInventory record.
"""

from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import Identifier, Integer, String

domain = Domain()
domain.config["event_processing"] = "sync"


class ProductAdded(Event, part_of="Product"):
    """Raised when a product is created."""

    product_id: Identifier(required=True)
    name: String(required=True)
    stock_quantity: Integer(required=True)


class Product(Aggregate):
    """An item the store sells."""

    name: String(required=True)
    stock_quantity: Integer(default=0)

    @classmethod
    def create(cls, name, stock_quantity=0):
        product = cls(name=name, stock_quantity=stock_quantity)
        product.raise_(
            ProductAdded(
                product_id=product.id,
                name=product.name,
                stock_quantity=product.stock_quantity,
            )
        )
        return product


class ProductInventory(Projection):
    """A read model that answers stock queries for one product."""

    product_id: Identifier(identifier=True, required=True)
    name: String(required=True)
    stock_quantity: Integer(default=0)


class ProductInventoryProjector(
    Projector,
    projector_for=ProductInventory,
    aggregates=[Product],
):
    """Writes ProductInventory records from Product events."""

    @on(ProductAdded)
    def on_product_added(self, event: ProductAdded):
        repo = domain.repository_for(ProductInventory)
        inventory = ProductInventory(
            product_id=event.product_id,
            name=event.name,
            stock_quantity=event.stock_quantity,
        )
        repo.add(inventory)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        product = Product.create(name="Laptop", stock_quantity=50)
        domain.repository_for(Product).add(product)

        inventory = domain.repository_for(ProductInventory).get(product.id)
        print(f"Product: {product.name} (Stock: {product.stock_quantity})")
        print(f"Projection: {inventory.name} (Stock: {inventory.stock_quantity})")
        assert inventory.stock_quantity == 50
        print("Single-aggregate projector working correctly!")
