from protean import Aggregate, DatabaseModel, Domain
from protean.fields import field

domain = Domain(name="Customers")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///:memory:",
}


# --8<-- [start:rename]
import sqlalchemy as sa


class Customer(Aggregate):
    name: str = field(max_length=50)
    email: str | None = field(max_length=254, default=None)


class CustomerModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    name: sa.Column[str] = sa.Column("full_name")


# --8<-- [end:rename]

domain.init()
