# isort: skip_file
from protean import DatabaseModel, Domain
from protean.fields import String

d = Domain()


@d.aggregate
class Customer:
    name = String(referenced_as="full_name")


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="legacy_customers"):
    pass
