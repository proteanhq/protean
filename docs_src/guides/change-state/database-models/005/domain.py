import sqlalchemy as sa

from protean import Aggregate, DatabaseModel, Domain
from protean.fields import String

domain = Domain(name="Customers")
domain.config["databases"]["default"] = {
    "provider": "sqlite",
    "database_uri": "sqlite:///:memory:",
}


# --8<-- [start:rename]
class Customer(Aggregate):
    name = String(max_length=50, required=True)
    email = String(max_length=254)


class CustomerModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    name = sa.Column("full_name")


# --8<-- [end:rename]

domain.init()
