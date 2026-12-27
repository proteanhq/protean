# isort: skip_file
import sqlalchemy as sa
from protean import DatabaseModel, Domain, Projection, ValueObject
from protean.fields import auto

d = Domain()


class Address(ValueObject):
    city: str | None = None


class Report(Projection):
    report_id: str = auto(identifier=True)
    address: Address | None = None


class ReportSqliteModel(DatabaseModel, part_of=Report, database_type="sqlite"):
    address_city = sa.Column("town")
    report_id = sa.Column("report_key")
