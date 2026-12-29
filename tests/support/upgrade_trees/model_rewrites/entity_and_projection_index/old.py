# isort: skip_file
from protean import Domain, Index
from protean.fields import Identifier, String

d = Domain()


@d.aggregate
class Customer:
    name = String(max_length=20)


@d.entity(
    part_of=Customer,
    indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON contact (phone)")],
)
class Contact:
    phone = String(max_length=20)


@d.projection(
    indexes=[Index.from_sql("sqlite", "CREATE INDEX b ON report (title)")],
)
class Report:
    key = Identifier(identifier=True)
    title = String(max_length=20)
