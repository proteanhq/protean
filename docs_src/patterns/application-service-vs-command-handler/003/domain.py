from protean import Aggregate, ApplicationService, Domain

domain = Domain(name="ApplicationServiceProducts")

# --8<-- [start:product_service]
from protean import current_domain
from protean.core.application_service import use_case
from protean.fields import Auto, Float, String


class Product(Aggregate):
    product_id: Auto(identifier=True)
    name: String(required=True, max_length=100)
    price: Float(required=True)


class ProductService(ApplicationService, part_of=Product):
    @use_case
    def create_product(self, name: str, price: float) -> Product:
        repo = current_domain.repository_for(Product)
        product = Product(name=name, price=price)
        repo.add(product)
        return product


# --8<-- [end:product_service]

domain.init()

from fastapi import FastAPI
from pydantic import BaseModel

from protean.integrations.fastapi import DomainContextMiddleware

app = FastAPI()
app.add_middleware(DomainContextMiddleware, route_domain_map={"/": domain})


class CreateProductRequest(BaseModel):
    name: str
    price: float


# --8<-- [start:endpoint]
@app.post("/products")
def create_product(payload: CreateProductRequest):
    service = ProductService()
    product = service.create_product(
        name=payload.name,
        price=payload.price,
    )
    return {"id": str(product.product_id), "name": product.name}


# --8<-- [end:endpoint]
