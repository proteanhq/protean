# isort: skip_file
from protean import Aggregate, DatabaseModel, Domain, Entity, Index, Projection
from protean.fields import auto, field

d = Domain()


class Customer(Aggregate):
    name: str | None = field(max_length=20, default=None)


class Contact(Entity, part_of=Customer):
    phone: str | None = field(max_length=20, default=None)


class ContactModel(
    DatabaseModel,
    part_of=Contact,
    indexes=[Index.from_sql("sqlite", "CREATE INDEX a ON contact (phone)")],
):
    pass


class Report(Projection):
    key: str = auto(identifier=True)
    title: str | None = field(max_length=20, default=None)


class ReportModel(
    DatabaseModel,
    part_of=Report,
    indexes=[Index.from_sql("sqlite", "CREATE INDEX b ON report (title)")],
):
    pass
