from protean import Domain, Index
from protean.core.database_model import BaseDatabaseModel
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate
class Product:
    name = String(max_length=100)


@domain.database_model(
    part_of=Product,
    indexes=[
        Index.from_sql(
            "sqlite",
            "CREATE INDEX ix_product_tagged ON product (name) WHERE name != ':draft'",
            name="ix_product_tagged",
        ),
    ],
)
class ProductModel(BaseDatabaseModel):
    pass
