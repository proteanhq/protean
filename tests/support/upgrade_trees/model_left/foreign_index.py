# isort: skip_file
from protean import Aggregate, DatabaseModel, Domain, Index
from protean.fields import String

d = Domain()


class Other:
    @staticmethod
    def from_sql(dialect, column):
        return Index(column)


class Customer(Aggregate, indexes=[Other.from_sql("sqlite", "email")]):
    email = String(max_length=20)


class Supplier(Aggregate):
    name = String(max_length=20, referenced_as="full_name")
    email = String(max_length=20)


class SupplierModel(
    DatabaseModel, part_of=Supplier, indexes=[Other.from_sql("sqlite", "name")]
):
    pass
