# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="Shop")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///:memory:",
}


class Product(Aggregate):
    name: str | None = field(max_length=50, default=None)
    price: int | None = None


domain.init()

with domain.domain_context():
    metadata = domain.databases["default"].metadata
    tables = {
        table.name: sorted(column.name for column in table.columns)
        for table in metadata.sorted_tables
    }

print(tables)  # {'product': ['_version', 'id', 'name', 'price']}
# --8<-- [end:full]
