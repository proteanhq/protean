"""Publish fact events from an event-sourced Product beside a standard Category.

Usage:
    from es_aggregate_fact_events import Product, Category, domain

    domain.init(traverse=False)
    with domain.domain_context():
        product = Product.create(
            product_id="PROD-001", name="Widget", price=29.99, category_id="CAT-001"
        )
"""

from decimal import Decimal as D

from protean import Domain
from protean.core.aggregate import apply
from protean.fields import Decimal, Identifier, String

domain = Domain()
domain.config["event_processing"] = "sync"


@domain.aggregate
class Category:
    """A group of related products."""

    category_id: Identifier(identifier=True)
    name: String(required=True, max_length=100)
    description: String(max_length=500)


@domain.event(part_of="Product")
class ProductCreated:
    """A product was listed in the catalog."""

    product_id: Identifier(required=True)
    name: String(required=True)
    price: Decimal(precision=19, scale=4, required=True)
    category_id: Identifier()


@domain.event(part_of="Product")
class ProductPriceChanged:
    """A product's price changed."""

    product_id: Identifier(required=True)
    old_price: Decimal(precision=19, scale=4, required=True)
    new_price: Decimal(precision=19, scale=4, required=True)


@domain.event(part_of="Product")
class ProductDiscontinued:
    """A product was discontinued."""

    product_id: Identifier(required=True)
    reason: String()


@domain.aggregate(event_sourced=True, fact_events=True)
class Product:
    """A product that the store sells."""

    product_id: Identifier(identifier=True)
    name: String(required=True, max_length=200)
    price: Decimal(precision=19, scale=4, required=True, min_value=0.01)
    category_id: Identifier()
    status: String(max_length=20, default="ACTIVE")

    @classmethod
    def create(cls, product_id, name, price, category_id=None):
        if price <= 0:
            raise ValueError("Price must be positive")
        product = cls(
            product_id=product_id, name=name, price=price, category_id=category_id
        )
        product.raise_(
            ProductCreated(
                product_id=product_id,
                name=name,
                price=price,
                category_id=category_id,
            )
        )
        return product

    def change_price(self, new_price):
        if new_price <= 0:
            raise ValueError("Price must be positive")
        if self.status != "ACTIVE":
            raise ValueError("Cannot change price of discontinued product")
        old_price = self.price
        self.raise_(
            ProductPriceChanged(
                product_id=self.product_id,
                old_price=old_price,
                new_price=new_price,
            )
        )

    def discontinue(self, reason=""):
        if self.status == "DISCONTINUED":
            raise ValueError("Product is already discontinued")
        self.raise_(ProductDiscontinued(product_id=self.product_id, reason=reason))

    @apply
    def product_created(self, event: ProductCreated):
        self.product_id = event.product_id
        self.name = event.name
        self.price = event.price
        self.category_id = event.category_id
        self.status = "ACTIVE"

    @apply
    def price_changed(self, event: ProductPriceChanged):
        self.price = event.new_price

    @apply
    def discontinued(self, event: ProductDiscontinued):
        self.status = "DISCONTINUED"


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        category = Category(
            category_id="CAT-001",
            name="Electronics",
            description="Electronic devices and accessories",
        )
        print(f"Category (standard): {category.name}")

        product = Product.create(
            product_id="PROD-001",
            name="Wireless Mouse",
            price=29.99,
            category_id="CAT-001",
        )
        print(f"\nProduct (ES+facts): {product.name}, ${product.price:.2f}")
        print(f"Delta events: {len(product._events)}")

        product.change_price(D("24.99"))
        print(f"After price change: ${product.price:.2f}")
        print(f"Delta events: {len(product._events)}")

        product.discontinue(reason="Replaced by v2")
        print(f"After discontinue: status={product.status}")
        print(f"Total delta events: {len(product._events)}")
