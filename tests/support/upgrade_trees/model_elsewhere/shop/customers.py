from protean import Aggregate, DatabaseModel
from protean.fields import String


class Customer(Aggregate):
    email = String(max_length=50)


class Supplier(Aggregate):
    title = String(max_length=50, referenced_as="supplier_title")


class SupplierSqliteModel(DatabaseModel, part_of=Supplier, database_type="sqlite"):
    pass
