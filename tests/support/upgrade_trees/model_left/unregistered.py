# isort: skip_file
from protean import Aggregate, DatabaseModel, Domain
from protean.fields import String

d = Domain()


class Customer(Aggregate):
    customer = String(referenced_as="customer_name")


class Supplier(Aggregate):
    supplier = String(referenced_as="supplier_name")


if d.config["debug"]:

    class CustomerSqliteModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
        pass


def test_supplier():
    test_domain = Domain()

    class SupplierSqliteModel(
        DatabaseModel, domain=test_domain, part_of=Supplier, database_type="sqlite"
    ):
        pass
