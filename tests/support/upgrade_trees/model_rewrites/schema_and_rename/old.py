# isort: skip_file
from protean import Domain
from protean.fields import String

d = Domain()


@d.aggregate(schema_name="crm_customers")
class Customer:
    name = String(max_length=50, referenced_as="full_name")
