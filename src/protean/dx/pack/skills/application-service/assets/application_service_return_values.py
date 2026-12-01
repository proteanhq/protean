"""Return an id, a status, an aggregate or nothing from application service use cases.

Usage:
    domain.init(traverse=False)
    with domain.domain_context():
        svc = ProductApplicationServices()
        product_id = svc.create_product(name="Widget", sku="WDG-001", price=29.99)
        svc.update_price(product_id=product_id, new_price=D("34.99"))
        product = svc.get_product(product_id=product_id)
"""

from decimal import Decimal as D

from protean import Domain, current_domain, use_case
from protean.fields import Decimal, Identifier, String

domain = Domain()


@domain.aggregate
class Product:
    """A product in the catalog, from draft to active to discontinued."""

    name: String(required=True)
    sku: String(required=True)
    price: Decimal(precision=19, scale=4, required=True)
    status: String(choices=["DRAFT", "ACTIVE", "DISCONTINUED"], default="DRAFT")

    def update_price(self, new_price: D):
        self.price = new_price

    def activate(self):
        self.status = "ACTIVE"

    def discontinue(self):
        self.status = "DISCONTINUED"


@domain.application_service(part_of=Product)
class ProductApplicationServices:
    """Use cases that create, change and load products."""

    @use_case
    def create_product(self, name: str, sku: str, price: D) -> Identifier:
        product = Product(name=name, sku=sku, price=price)
        current_domain.repository_for(Product).add(product)
        return product.id

    @use_case
    def update_price(self, product_id: Identifier, new_price: D) -> None:
        product = current_domain.repository_for(Product).get(product_id)
        product.update_price(new_price)
        current_domain.repository_for(Product).add(product)

    @use_case
    def activate_product(self, product_id: Identifier) -> str:
        product = current_domain.repository_for(Product).get(product_id)
        product.activate()
        current_domain.repository_for(Product).add(product)
        return product.status

    @use_case
    def get_product(self, product_id: Identifier) -> Product:
        return current_domain.repository_for(Product).get(product_id)


if __name__ == "__main__":
    domain.init(traverse=False)

    with domain.domain_context():
        svc = ProductApplicationServices()

        product_id = svc.create_product(name="Widget", sku="WDG-001", price=29.99)
        print(f"Created product ID: {product_id}")

        result = svc.update_price(product_id=product_id, new_price=D("34.99"))
        print(f"Update result: {result}")

        status = svc.activate_product(product_id=product_id)
        print(f"Product status: {status}")

        product = svc.get_product(product_id=product_id)
        print(f"Product: {product.name}, ${product.price}, {product.status}")
