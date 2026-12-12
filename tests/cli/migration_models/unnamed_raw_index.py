from protean import Domain, Index
from protean.core.database_model import BaseDatabaseModel
from protean.fields import String

domain = Domain(name="Shop")


@domain.aggregate
class Product:
    name = String(max_length=50)


@domain.database_model(
    part_of=Product,
    indexes=[
        Index.from_sql(
            "sqlite", "CREATE UNIQUE INDEX ix_product_raw ON product (name)"
        ),
    ],
)
class ProductModel(BaseDatabaseModel):
    pass
