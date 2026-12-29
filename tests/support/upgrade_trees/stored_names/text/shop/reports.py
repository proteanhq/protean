# isort: skip_file
from protean import DatabaseModel, Projection
from protean.fields import auto, field
from shop.addresses import Address


class CustomerReport(Projection):
    report_id: str = auto(identifier=True)
    title: str | None = field(max_length=50, default=None)
    address: Address | None = None


class CustomerReportMemoryModel(
    DatabaseModel,
    part_of=CustomerReport,
    database_type="memory",
):
    address_city = "town"
    title = "heading"
