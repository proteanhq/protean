"""Add catalog queries to a custom Product repository.

Usage:
    repo = domain.repository_for(Product)
    active_products = repo.find_active()
    cheap_products = repo.find_affordable(max_price=50.0)
"""

from decimal import Decimal as D

from protean import Domain, Index
from protean.fields import Boolean, Decimal, Identifier, String

domain = Domain()


@domain.aggregate(
    indexes=[Index("category"), Index("is_active"), Index("price"), Index("name")]
)
class Product:
    """An item in an online store's catalog."""

    product_id: Identifier(identifier=True)
    name: String(required=True, max_length=200)
    category: String(required=True, max_length=50)
    price: Decimal(precision=19, scale=4, required=True)
    is_active: Boolean(default=True)

    def deactivate(self):
        self.is_active = False

    def update_price(self, new_price: D):
        if new_price < 0:
            raise ValueError("Price cannot be negative")
        self.price = new_price


@domain.repository(part_of=Product)
class ProductRepository:
    """Catalog queries over products."""

    def find_by_category(self, category: str):
        return self.query.filter(category=category).all()

    def find_active(self):
        return self.query.filter(is_active=True).all()

    def find_affordable(self, max_price: D):
        return self.query.filter(price__lte=max_price).all()

    def find_by_name(self, name: str):
        return self.find_by(name=name)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        repo = domain.repository_for(Product)

        repo.add(
            Product(
                product_id="PROD-001",
                name="Widget",
                category="electronics",
                price=29.99,
            )
        )
        repo.add(
            Product(
                product_id="PROD-002",
                name="Gadget",
                category="electronics",
                price=79.99,
            )
        )
        repo.add(
            Product(
                product_id="PROD-003",
                name="Book",
                category="books",
                price=14.99,
            )
        )

        electronics = repo.find_by_category("electronics")
        print(f"Electronics: {len(electronics)} items")

        affordable = repo.find_affordable(max_price=50.0)
        print(f"Affordable items: {len(affordable)} items")

        active = repo.find_active()
        print(f"Active items: {len(active)} items")
