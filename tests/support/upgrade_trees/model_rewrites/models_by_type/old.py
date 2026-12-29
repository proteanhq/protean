from protean import DatabaseModel, Domain
from protean.fields import String

d = Domain()


@d.aggregate(schema_name="crm_customers")
class Customer:
    email = String()


class CustomerPostgresqlModel(
    DatabaseModel, part_of=Customer, database_type="postgresql"
):
    pass


class CustomerElasticsearchModel(
    DatabaseModel,
    part_of=Customer,
    database_type="elasticsearch",
    schema_name="customer_index",
):
    pass
