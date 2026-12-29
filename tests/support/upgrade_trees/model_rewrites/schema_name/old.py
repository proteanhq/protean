from protean import Domain
from protean.fields import String

d = Domain()


@d.aggregate(schema_name="crm_customers")
class Customer:
    email = String()


@d.entity(part_of=Customer, schema_name="crm_contacts")
class Contact:
    phone = String()


@d.projection(schema_name="crm_reports")
class Report:
    title = String(identifier=True, max_length=50)
