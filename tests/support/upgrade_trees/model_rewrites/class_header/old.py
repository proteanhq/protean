# isort: skip_file
from protean import Aggregate, Domain, Entity, Index, Projection
from protean.fields import String

d = Domain()


class Customer(
    Aggregate,
    schema_name="crm_customers",
    indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON crm_customers (email)")],
):
    email = String(max_length=50)


class Contact(Entity, part_of=Customer, schema_name="crm_contacts"):
    phone = String(referenced_as="number")


class Report(Projection, schema_name="crm_reports"):
    title = String(identifier=True, max_length=50)
