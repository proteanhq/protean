# isort: skip_file
from protean import Domain
from protean.core.aggregate import BaseAggregate
from protean.fields import String

d = Domain()


@d.aggregate(schema_name="crm_customers")
class Customer(BaseAggregate):
    name = String(max_length=50, referenced_as="full_name")
