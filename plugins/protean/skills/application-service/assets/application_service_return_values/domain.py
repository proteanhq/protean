"""Return an id, a status, an aggregate or nothing from application service use cases.

Usage:
    with domain.domain_context():
        svc = ProductApplicationServices()
        product_id = svc.create_product(name="Widget", sku="WDG-001", price=29.99)
        svc.update_price(product_id=product_id, new_price=Decimal("34.99"))
        product = svc.get_product(product_id=product_id)
"""

from decimal import Decimal

from protean import Aggregate, ApplicationService, Domain, current_domain, use_case
from protean.fields import field

domain = Domain()


class Product(Aggregate):
    """A product in the catalog."""

    name: str = field(max_length=100)
    sku: str = field(max_length=50)
    price: Decimal = field(precision=19, scale=4)
    status: str = field(
        max_length=20, choices=["DRAFT", "ACTIVE", "DISCONTINUED"], default="DRAFT"
    )

    def update_price(self, new_price: Decimal):
        self.price = new_price

    def activate(self):
        self.status = "ACTIVE"

    def discontinue(self):
        self.status = "DISCONTINUED"


class ProductApplicationServices(ApplicationService, part_of=Product):
    """Use cases for the product catalog."""

    @use_case
    def create_product(self, name: str, sku: str, price: Decimal) -> str:
        product = Product(name=name, sku=sku, price=price)
        current_domain.repository_for(Product).add(product)
        return product.id

    @use_case
    def update_price(self, product_id: str, new_price: Decimal) -> None:
        product = current_domain.repository_for(Product).get(product_id)
        product.update_price(new_price)
        current_domain.repository_for(Product).add(product)

    @use_case
    def activate_product(self, product_id: str) -> str:
        product = current_domain.repository_for(Product).get(product_id)
        product.activate()
        current_domain.repository_for(Product).add(product)
        return product.status

    @use_case
    def get_product(self, product_id: str) -> Product:
        return current_domain.repository_for(Product).get(product_id)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        svc = ProductApplicationServices()

        product_id = svc.create_product(name="Widget", sku="WDG-001", price=29.99)
        print(f"Created product ID: {product_id}")

        result = svc.update_price(product_id=product_id, new_price=Decimal("34.99"))
        print(f"Update result: {result}")

        status = svc.activate_product(product_id=product_id)
        print(f"Product status: {status}")

        product = svc.get_product(product_id=product_id)
        print(f"Product: {product.name}, ${product.price}, {product.status}")
