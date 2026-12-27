# isort: skip_file
from protean import Domain
from protean.fields import Identifier, String, ValueObject

d = Domain()


@d.value_object
class Address:
    city = String(referenced_as="town")


@d.projection
class Report:
    report_id = Identifier(identifier=True, referenced_as="report_key")
    address = ValueObject(Address)
