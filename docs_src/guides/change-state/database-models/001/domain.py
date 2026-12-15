# The page shows this import above the aggregate, so it sits at the top here.
# --8<-- [start:import]

# --8<-- [end:import]
# isort: split
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import Float, String, Text

domain = Domain()


# --8<-- [start:custom_model]
class Product(Aggregate):
    name = String(required=True)
    description = Text()
    price = Float()


class ProductModel(DatabaseModel, part_of=Product, schema_name="products"):
    pass  # Empty -- just override the schema name


# --8<-- [end:custom_model]


# --8<-- [start:options]
class ProductReportingModel(
    DatabaseModel,
    part_of=Product,
    schema_name="product_reports",
    database_type="postgresql",
):
    pass


# --8<-- [end:options]

if __name__ == "__main__":
    domain.init()
    with domain.domain_context():
        model_cls = domain.repository_for(Product)._dao.database_model_cls
        product = Product(name="Pen", description="A blue pen", price=1.5)
        print(model_cls.to_entity(model_cls.from_entity(product)) == product)
