# isort: skip_file
import sqlalchemy as sa
from protean import Aggregate, DatabaseModel, Domain, Entity, Index, Projection
from protean.fields import field

d = Domain()


class Customer(Aggregate):
    email: str | None = field(max_length=50, default=None)


class CustomerModel(
    DatabaseModel,
    part_of=Customer,
    schema_name="crm_customers",
    indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON crm_customers (email)")],
):
    pass


class Contact(Entity, part_of=Customer):
    phone: str | None = None


class ContactModel(DatabaseModel, part_of=Contact, schema_name="crm_contacts"):
    pass


class ContactSqliteModel(
    DatabaseModel,
    part_of=Contact,
    database_type="sqlite",
    schema_name="crm_contacts",
):
    phone = sa.Column("number")


class Report(Projection):
    title: str = field(identifier=True, max_length=50)


class ReportModel(DatabaseModel, part_of=Report, schema_name="crm_reports"):
    pass
