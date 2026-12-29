"""Track warehouse stock and reservations in an InventoryStatus read model."""

from decimal import Decimal

from protean import Aggregate, Domain, Event, Projection, Projector
from protean.core.projector import on
from protean.fields import field

domain = Domain()
domain.config["event_processing"] = "sync"


class ItemStocked(Event, part_of="Warehouse"):
    """A new item was stocked in the warehouse."""

    warehouse_id: str
    sku: str = field(max_length=50)
    item_name: str = field(max_length=200)
    quantity: int
    unit_cost: Decimal = field(precision=19, scale=4)


class ItemRestocked(Event, part_of="Warehouse"):
    """More stock arrived for an item."""

    warehouse_id: str
    sku: str = field(max_length=50)
    added_quantity: int


class StockReserved(Event, part_of="Warehouse"):
    """Stock was reserved for an order."""

    warehouse_id: str
    sku: str = field(max_length=50)
    reserved_quantity: int


class ReservationReleased(Event, part_of="Warehouse"):
    """A reservation was released back to available stock."""

    warehouse_id: str
    sku: str = field(max_length=50)
    released_quantity: int


class Warehouse(Aggregate):
    """The stock of one SKU in a warehouse."""

    sku: str = field(max_length=50)
    item_name: str = field(max_length=200)
    stock_on_hand: int = 0
    reserved: int = 0
    unit_cost: Decimal = field(precision=19, scale=4, default=Decimal(0))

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


class InventoryStatus(Projection):
    """The stock position of one item in one warehouse."""

    warehouse_id: str = field(identifier=True, max_length=36)
    sku: str = field(max_length=50)
    item_name: str = field(max_length=200)
    stock_on_hand: int = 0
    reserved: int = 0
    available: int = 0
    unit_cost: Decimal = field(precision=19, scale=4, default=Decimal(0))


class InventoryStatusProjector(
    Projector,
    projector_for=InventoryStatus,
    aggregates=[Warehouse],
):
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


domain.init()
