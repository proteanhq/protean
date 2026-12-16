"""Build a storefront ProductListing read model from Product events."""

from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import Decimal, Identifier, Integer, String

domain = Domain()
domain.config["event_processing"] = "sync"


class ProductAdded(Event, part_of="Product"):
    """A new product was listed in the catalog."""

    product_id: Identifier(required=True)
    name: String(required=True)
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(required=True)


class ProductPriceChanged(Event, part_of="Product"):
    """A product's price changed."""

    product_id: Identifier(required=True)
    new_price: Decimal(precision=19, scale=4, required=True)


class ProductStockUpdated(Event, part_of="Product"):
    """A product's stock quantity changed."""

    product_id: Identifier(required=True)
    new_stock: Integer(required=True)


class Product(Aggregate):
    """A product in the catalog."""

    name: String(required=True, max_length=200)
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(default=0)

    @classmethod
    def create(cls, name, price, stock_quantity=0):
        product = cls(name=name, price=price, stock_quantity=stock_quantity)
        product.raise_(
            ProductAdded(
                product_id=product.id,
                name=product.name,
                price=product.price,
                stock_quantity=product.stock_quantity,
            )
        )
        return product

    def update_price(self, new_price):
        self.price = new_price
        self.raise_(
            ProductPriceChanged(
                product_id=self.id,
                new_price=new_price,
            )
        )

    def adjust_stock(self, new_stock):
        self.stock_quantity = new_stock
        self.raise_(
            ProductStockUpdated(
                product_id=self.id,
                new_stock=new_stock,
            )
        )


class ProductListing(Projection):
    """A product as the storefront lists it."""

    product_id: Identifier(identifier=True, required=True)
    name: String(max_length=200, required=True)
    price: Decimal(precision=19, scale=4, required=True)
    stock_quantity: Integer(default=0)


class ProductListingProjector(
    Projector,
    projector_for=ProductListing,
    aggregates=[Product],
):
    """Writes ProductListing records from Product events."""

    @on(ProductAdded)
    def on_product_added(self, event: ProductAdded):
        repo = domain.repository_for(ProductListing)
        listing = ProductListing(
            product_id=event.product_id,
            name=event.name,
            price=event.price,
            stock_quantity=event.stock_quantity,
        )
        repo.add(listing)

    @on(ProductPriceChanged)
    def on_price_changed(self, event: ProductPriceChanged):
        repo = domain.repository_for(ProductListing)
        listing = repo.get(event.product_id)
        listing.price = event.new_price
        repo.add(listing)

    @on(ProductStockUpdated)
    def on_stock_updated(self, event: ProductStockUpdated):
        repo = domain.repository_for(ProductListing)
        listing = repo.get(event.product_id)
        listing.stock_quantity = event.new_stock
        repo.add(listing)


domain.init()
