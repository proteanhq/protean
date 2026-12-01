"""Track warehouse stock and reservations in an InventoryStatus read model."""

from protean import Domain
from protean.core.projector import on
from protean.fields import Decimal, Identifier, Integer, String

domain = Domain(__name__)
domain.config["event_processing"] = "sync"


@domain.event(part_of="Warehouse")
class ItemStocked:
    """A new item was stocked in the warehouse."""

    warehouse_id: Identifier(required=True)
    sku: String(required=True)
    item_name: String(required=True)
    quantity: Integer(required=True)
    unit_cost: Decimal(precision=19, scale=4, required=True)


@domain.event(part_of="Warehouse")
class ItemRestocked:
    """More stock arrived for an item."""

    warehouse_id: Identifier(required=True)
    sku: String(required=True)
    added_quantity: Integer(required=True)


@domain.event(part_of="Warehouse")
class StockReserved:
    """Stock was reserved for an order."""

    warehouse_id: Identifier(required=True)
    sku: String(required=True)
    reserved_quantity: Integer(required=True)


@domain.event(part_of="Warehouse")
class ReservationReleased:
    """A reservation was released back to available stock."""

    warehouse_id: Identifier(required=True)
    sku: String(required=True)
    released_quantity: Integer(required=True)


@domain.aggregate
class Warehouse:
    """The stock of one SKU in a warehouse."""

    sku: String(required=True, max_length=50)
    item_name: String(required=True, max_length=200)
    stock_on_hand: Integer(default=0)
    reserved: Integer(default=0)
    unit_cost: Decimal(precision=19, scale=4, default=0)

    @classmethod
    def stock_item(cls, sku, item_name, quantity, unit_cost):
        warehouse = cls(
            sku=sku,
            item_name=item_name,
            stock_on_hand=quantity,
            unit_cost=unit_cost,
        )
        warehouse.raise_(
            ItemStocked(
                warehouse_id=warehouse.id,
                sku=sku,
                item_name=item_name,
                quantity=quantity,
                unit_cost=unit_cost,
            )
        )
        return warehouse

    def restock(self, quantity):
        self.stock_on_hand += quantity
        self.raise_(
            ItemRestocked(
                warehouse_id=self.id,
                sku=self.sku,
                added_quantity=quantity,
            )
        )

    def reserve(self, quantity):
        self.reserved += quantity
        self.raise_(
            StockReserved(
                warehouse_id=self.id,
                sku=self.sku,
                reserved_quantity=quantity,
            )
        )

    def release_reservation(self, quantity):
        self.reserved -= quantity
        self.raise_(
            ReservationReleased(
                warehouse_id=self.id,
                sku=self.sku,
                released_quantity=quantity,
            )
        )


@domain.projection
class InventoryStatus:
    """An item's stock on hand, reserved and available quantities, and unit cost."""

    warehouse_id: Identifier(identifier=True, required=True)
    sku: String(max_length=50, required=True)
    item_name: String(max_length=200, required=True)
    stock_on_hand: Integer(default=0)
    reserved: Integer(default=0)
    available: Integer(default=0)
    unit_cost: Decimal(precision=19, scale=4, default=0)


@domain.projector(projector_for=InventoryStatus, aggregates=[Warehouse])
class InventoryStatusProjector:
    """Writes InventoryStatus records from Warehouse events."""

    @on(ItemStocked)
    def on_item_stocked(self, event: ItemStocked):
        repo = domain.repository_for(InventoryStatus)
        status = InventoryStatus(
            warehouse_id=event.warehouse_id,
            sku=event.sku,
            item_name=event.item_name,
            stock_on_hand=event.quantity,
            reserved=0,
            available=event.quantity,
            unit_cost=event.unit_cost,
        )
        repo.add(status)

    @on(ItemRestocked)
    def on_item_restocked(self, event: ItemRestocked):
        repo = domain.repository_for(InventoryStatus)
        status = repo.get(event.warehouse_id)
        status.stock_on_hand += event.added_quantity
        status.available += event.added_quantity
        repo.add(status)

    @on(StockReserved)
    def on_stock_reserved(self, event: StockReserved):
        repo = domain.repository_for(InventoryStatus)
        status = repo.get(event.warehouse_id)
        status.reserved += event.reserved_quantity
        status.available -= event.reserved_quantity
        repo.add(status)

    @on(ReservationReleased)
    def on_reservation_released(self, event: ReservationReleased):
        repo = domain.repository_for(InventoryStatus)
        status = repo.get(event.warehouse_id)
        status.reserved -= event.released_quantity
        status.available += event.released_quantity
        repo.add(status)
