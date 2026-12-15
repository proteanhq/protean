# --8<-- [start:elements]
from protean import Aggregate, Domain, Event, Projection, Projector, current_domain
from protean.core.projector import on
from protean.fields import Identifier, Integer, String

domain = Domain(name="Warehouse")


class InventoryItem(Aggregate):
    sku: String(required=True)
    quantity: Integer(default=0)


class StockDepleted(Event, part_of=InventoryItem):
    item_id: Identifier(required=True)
    sku: String(required=True)


class LowStockReport(Projection):
    item_id: Identifier(identifier=True)
    sku: String()
    status: String()


# --8<-- [end:elements]


# --8<-- [start:projector]
class LowStockReportProjector(
    Projector,
    projector_for=LowStockReport,
    aggregates=[InventoryItem],
    retries=8,
    backoff="exponential",
    retry_exceptions=["protean.exceptions.TransactionError"],
):
    @on(StockDepleted)
    def on_stock_depleted(self, event: StockDepleted):
        repository = current_domain.repository_for(LowStockReport)
        report = repository.get_or_none(event.item_id) or LowStockReport(
            item_id=event.item_id, sku=event.sku
        )
        report.status = "OUT_OF_STOCK"
        repository.add(report)


# --8<-- [end:projector]

domain.init()
