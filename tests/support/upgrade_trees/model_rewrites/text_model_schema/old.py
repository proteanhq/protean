# isort: skip_file
from protean import DatabaseModel, Domain
from protean.fields import String

d = Domain()


@d.aggregate(schema_name="crm_customers")
class Customer:
    name = String(referenced_as="full_name")


class CustomerMemoryModel(DatabaseModel, part_of=Customer, database_type="memory"):
    pass


class CustomerSearchModel(
    DatabaseModel, part_of=Customer, database_type="elasticsearch"
):
    pass


class CustomerFileModel(DatabaseModel, part_of=Customer, database_type="sqlite"):
    pass
