"""Upgrade ProductPriceChanged from v1 to v4 through a chain of upcasters.

Usage:
    from upcaster_multi_step_chain import domain, ProductPriceChanged

    domain.init(traverse=False)
    with domain.domain_context():
        chain = domain._upcaster_chain
        # A v1 payload passes through every step up to v4.
        result = chain.upcast("UpcasterMultiStepChain.ProductPriceChanged", 1,
                              {"product_id": "P-1", "price": 29.99})
"""

from protean import Domain
from protean.core.aggregate import apply
from protean.core.upcaster import BaseUpcaster
from protean.fields import Decimal, Float, Identifier, String

domain = Domain()


@domain.event(part_of="Product")
class ProductCreated:
    """Raised when a product is added to the catalog."""

    product_id = Identifier(required=True)
    name = String(required=True, max_length=200)
    price = Decimal(precision=19, scale=4, required=True)
    currency = String(required=True)


@domain.event(part_of="Product")
class ProductPriceChanged:
    """Raised when a product's price changes."""

    __version__ = 4

    product_id = Identifier(required=True)
    new_price = Decimal(precision=19, scale=4, required=True)
    currency = String(required=True)
    discount_pct = Float(required=True)


@domain.upcaster(event_type=ProductPriceChanged, from_version=1, to_version=2)
class UpcastPriceChangedV1ToV2(BaseUpcaster):
    """Treats each price change from before v2 as a price in USD."""

    def upcast(self, data: dict) -> dict:
        data["currency"] = "USD"
        return data


@domain.upcaster(event_type=ProductPriceChanged, from_version=2, to_version=3)
class UpcastPriceChangedV2ToV3(BaseUpcaster):
    """Carries the price over to its v3 name."""

    def upcast(self, data: dict) -> dict:
        data["new_price"] = data.pop("price")
        return data


@domain.upcaster(event_type=ProductPriceChanged, from_version=3, to_version=4)
class UpcastPriceChangedV3ToV4(BaseUpcaster):
    """Gives each price change from before v4 no discount."""

    def upcast(self, data: dict) -> dict:
        data["discount_pct"] = 0.0
        return data


@domain.aggregate(event_sourced=True)
class Product:
    """An item in the catalog."""

    product_id = Identifier(identifier=True)
    name = String(required=True, max_length=200)
    price = Decimal(precision=19, scale=4, default=0)
    currency = String(default="USD")
    discount_pct = Float(default=0.0)

    @classmethod
    def create(cls, product_id, name, price, currency="USD"):
        product = cls(product_id=product_id, name=name, price=price, currency=currency)
        product.raise_(
            ProductCreated(
                product_id=product_id, name=name, price=price, currency=currency
            )
        )
        return product

    def change_price(self, new_price, currency=None, discount_pct=0.0):
        if new_price < 0:
            raise ValueError("Price cannot be negative")
        self.raise_(
            ProductPriceChanged(
                product_id=self.product_id,
                new_price=new_price,
                currency=currency or self.currency,
                discount_pct=discount_pct,
            )
        )

    @apply
    def on_created(self, event: ProductCreated):
        self.product_id = event.product_id
        self.name = event.name
        self.price = event.price
        self.currency = event.currency
        self.discount_pct = 0.0

    @apply
    def on_price_changed(self, event: ProductPriceChanged):
        self.price = event.new_price
        self.currency = event.currency
        self.discount_pct = event.discount_pct


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        chain = domain._upcaster_chain

        # The chain keys an event by its type name without the version suffix.
        base_type = ProductPriceChanged.__type__.rpartition(".")[0]
        print(f"Event base type: {base_type}")

        v1_data = {"product_id": "P-1", "price": 29.99}
        result = chain.upcast(base_type, 1, dict(v1_data))
        print(f"v1 -> v4: {result}")

        v2_data = {"product_id": "P-1", "price": 29.99, "currency": "EUR"}
        result = chain.upcast(base_type, 2, dict(v2_data))
        print(f"v2 -> v4: {result}")

        v3_data = {"product_id": "P-1", "new_price": 39.99, "currency": "GBP"}
        result = chain.upcast(base_type, 3, dict(v3_data))
        print(f"v3 -> v4: {result}")

        v4_data = {
            "product_id": "P-1",
            "new_price": 49.99,
            "currency": "JPY",
            "discount_pct": 10.0,
        }
        result = chain.upcast(base_type, 4, dict(v4_data))
        print(f"v4 (current): {result}")
