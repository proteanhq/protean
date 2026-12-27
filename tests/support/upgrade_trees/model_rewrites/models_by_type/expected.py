from protean import Aggregate, DatabaseModel, Domain

d = Domain()


class Customer(Aggregate):
    email: str | None = None


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass


class CustomerPostgresqlModel(
    DatabaseModel,
    part_of=Customer,
    database_type="postgresql",
    schema_name="crm_customers",
):
    pass


class CustomerElasticsearchModel(
    DatabaseModel,
    part_of=Customer,
    database_type="elasticsearch",
    schema_name="customer_index",
):
    pass
