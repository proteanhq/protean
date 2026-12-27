# isort: skip_file
from protean import DatabaseModel, Domain
from protean.fields import String

d = Domain()


@d.aggregate
class Customer:
    name = String(referenced_as="full_name")


class CustomerWarehouseModel(
    DatabaseModel, part_of=Customer, database_type="postgresql"
):
    pass
