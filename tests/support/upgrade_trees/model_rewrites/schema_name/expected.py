from protean import Aggregate, DatabaseModel, Domain, Entity, Projection
from protean.fields import field

d = Domain()


class Customer(Aggregate):
    email: str | None = None


class CustomerModel(DatabaseModel, part_of=Customer, schema_name="crm_customers"):
    pass


class Contact(Entity, part_of=Customer):
    phone: str | None = None


class ContactModel(DatabaseModel, part_of=Contact, schema_name="crm_contacts"):
    pass


class Report(Projection):
    title: str = field(identifier=True, max_length=50)


class ReportModel(DatabaseModel, part_of=Report, schema_name="crm_reports"):
    pass
