# isort: skip_file
from protean import Domain
from protean.fields import String
from warehouse import DatabaseModel

d = Domain()


@d.aggregate(
    schema_name="crm_customers",
)
class Customer:
    name = String()


table = DatabaseModel
