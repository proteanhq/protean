"""Update one ProductInventory projection from two Product event types.

Usage:
    product = Product.create(name="Laptop", stock_quantity=50)
    domain.repository_for(Product).add(product)
    # ProductInventoryProjector creates the inventory record.

    product.adjust_stock(-10)
    domain.repository_for(Product).add(product)
    # ProductInventoryProjector sets the record's stock to 40.
"""

from protean import Domain
from protean.core.projector import on
from protean.fields import Decimal, Identifier, Integer, String, Text

domain = Domain()
domain.config["event_processing"] = "sync"


@domain.event(part_of="Product")
class ProductAdded:
    """Raised when a product is created."""

    product_id: Identifier(required=True)
    name: String(required=True)
    description: Text(required=True)
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(required=True)


@domain.event(part_of="Product")
class StockAdjusted:
    """Raised when a product's stock level changes."""

    product_id: Identifier(required=True)
    quantity: Integer(required=True)
    new_stock_quantity: Integer(required=True)


@domain.aggregate
class Product:
    """An item the store sells."""

    name: String(required=True)
    description: Text()
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(default=0)

    @classmethod
    def create(cls, name, description, price, stock_quantity=0):
        product = cls(
            name=name,
            description=description,
            price=price,
            stock_quantity=stock_quantity,
        )
        product.raise_(
            ProductAdded(
                product_id=product.id,
                name=product.name,
                description=product.description,
                price=product.price,
                stock_quantity=product.stock_quantity,
            )
        )
        return product

    def adjust_stock(self, quantity):
        self.stock_quantity += quantity
        self.raise_(
            StockAdjusted(
                product_id=self.id,
                quantity=quantity,
                new_stock_quantity=self.stock_quantity,
            )
        )


@domain.projection
class ProductInventory:
    """A read model of one product for inventory views."""

    product_id: Identifier(identifier=True, required=True)
    name: String(required=True)
    description: Text(required=True)
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(default=0)


@domain.projector(projector_for=ProductInventory, aggregates=[Product])
class ProductInventoryProjector:
    """Writes ProductInventory records from Product events."""

    @on(ProductAdded)
    def on_product_added(self, event: ProductAdded):
        repo = domain.repository_for(ProductInventory)
        inventory = ProductInventory(
            product_id=event.product_id,
            name=event.name,
            description=event.description,
            price=event.price,
            stock_quantity=event.stock_quantity,
        )
        repo.add(inventory)

    @on(StockAdjusted)
    def on_stock_adjusted(self, event: StockAdjusted):
        repo = domain.repository_for(ProductInventory)
        inventory = repo.get(event.product_id)
        inventory.stock_quantity = event.new_stock_quantity
        repo.add(inventory)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        product = Product.create(
            name="Laptop",
            description="High-performance laptop",
            price=999.99,
            stock_quantity=50,
        )
        domain.repository_for(Product).add(product)

        inventory = domain.repository_for(ProductInventory).get(product.id)
        print(f"Initial stock: {inventory.stock_quantity}")
        assert inventory.stock_quantity == 50

        product.adjust_stock(-10)
        domain.repository_for(Product).add(product)

        inventory = domain.repository_for(ProductInventory).get(product.id)
        print(f"After adjustment: {inventory.stock_quantity}")
        assert inventory.stock_quantity == 40
        print("Multiple events projector working correctly!")
