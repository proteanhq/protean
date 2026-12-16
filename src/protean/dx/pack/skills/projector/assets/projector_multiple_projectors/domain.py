"""Keep two projections up to date from the same Product events.

Usage:
    product = Product.create(
        name="Laptop", description="A laptop", price=999.99, stock_quantity=50
    )
    domain.repository_for(Product).add(product)
    # Both projectors run: the inventory record holds stock_quantity=50, and the
    # catalog entry holds in_stock="YES".
"""

from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import Decimal, Identifier, Integer, String, Text

domain = Domain()
domain.config["event_processing"] = "sync"


class ProductAdded(Event, part_of="Product"):
    """Raised when a product is created."""

    product_id: Identifier(required=True)
    name: String(required=True)
    description: Text(required=True)
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(required=True)


class StockAdjusted(Event, part_of="Product"):
    """Raised when a product's stock level changes."""

    product_id: Identifier(required=True)
    quantity: Integer(required=True)
    new_stock_quantity: Integer(required=True)


class Product(Aggregate):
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


class ProductInventory(Projection):
    """The exact stock level of each product, for stock reports."""

    product_id: Identifier(identifier=True, required=True)
    name: String(required=True)
    description: Text(required=True)
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(default=0)


class ProductCatalog(Projection):
    """A read model of the products that shoppers browse in the storefront."""

    product_id: Identifier(identifier=True, required=True)
    name: String(required=True)
    description: Text(required=True)
    price: Decimal(precision=19, scale=4, required=True)
    in_stock: String(choices=["YES", "NO"], default="YES")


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


class ProductCatalogProjector(
    Projector,
    projector_for=ProductCatalog,
    aggregates=[Product],
):
    """Writes ProductCatalog entries from Product events."""

    @on(ProductAdded)
    def on_product_added(self, event: ProductAdded):
        repo = domain.repository_for(ProductCatalog)
        entry = ProductCatalog(
            product_id=event.product_id,
            name=event.name,
            description=event.description,
            price=event.price,
            in_stock="YES" if event.stock_quantity > 0 else "NO",
        )
        repo.add(entry)

    @on(StockAdjusted)
    def on_stock_adjusted(self, event: StockAdjusted):
        repo = domain.repository_for(ProductCatalog)
        entry = repo.get(event.product_id)
        entry.in_stock = "YES" if event.new_stock_quantity > 0 else "NO"
        repo.add(entry)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        product = Product.create(
            name="Laptop",
            description="High-performance laptop",
            price=999.99,
            stock_quantity=50,
        )
        domain.repository_for(Product).add(product)

        inventory = domain.repository_for(ProductInventory).get(product.id)
        catalog = domain.repository_for(ProductCatalog).get(product.id)

        print(f"Inventory: {inventory.name}, Stock: {inventory.stock_quantity}")
        print(f"Catalog: {catalog.name}, In Stock: {catalog.in_stock}")
        assert inventory.stock_quantity == 50
        assert catalog.in_stock == "YES"

        product.adjust_stock(-50)
        domain.repository_for(Product).add(product)

        inventory = domain.repository_for(ProductInventory).get(product.id)
        catalog = domain.repository_for(ProductCatalog).get(product.id)

        print("\nAfter selling all stock:")
        print(f"Inventory: Stock: {inventory.stock_quantity}")
        print(f"Catalog: In Stock: {catalog.in_stock}")
        assert inventory.stock_quantity == 0
        assert catalog.in_stock == "NO"
        print("\nMultiple projectors working correctly!")
