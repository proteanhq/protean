# isort: skip_file
import sqlalchemy as sa
from protean import DatabaseModel, Projection
from protean.fields import auto, field
from shop.addresses import Address


class CustomerReport(Projection):
    report_id: str = auto(identifier=True)
    title: str | None = field(max_length=50, default=None)
    address: Address | None = None


class CustomerReportSqliteModel(
    DatabaseModel,
    part_of=CustomerReport,
    database_type="sqlite",
):
    address_city = sa.Column("town")
    title = sa.Column("heading")
