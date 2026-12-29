"""Serve a Shipment router from a FastAPI app factory.

Usage:
    # Start the server (needs: pip install "protean[server]")
    python api_endpoint_complete_router/domain.py

    # Create a shipment
    curl -X POST http://localhost:8000/shipments \\
        -H "Content-Type: application/json" \\
        -d '{"shipment_id": "SHP-001", "origin": "NYC", "destination": "LAX", "weight": 25.5}'

    # Update tracking
    curl -X PUT http://localhost:8000/shipments/SHP-001/tracking \\
        -H "Content-Type: application/json" \\
        -d '{"tracking_number": "TRACK-12345", "carrier": "FedEx"}'

    # Mark as delivered
    curl -X PUT http://localhost:8000/shipments/SHP-001/deliver

    # Cancel shipment (409, because it is already delivered)
    curl -X PUT http://localhost:8000/shipments/SHP-001/cancel \\
        -H "Content-Type: application/json" \\
        -d '{"reason": "Customer changed address"}'
"""

from datetime import UTC, datetime

from fastapi import APIRouter, FastAPI
from pydantic import BaseModel

from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.exceptions import InvalidStateError
from protean.fields import auto, field
from protean.integrations.fastapi import (
    DomainContextMiddleware,
    register_exception_handlers,
)

domain = Domain()


class Shipment(Aggregate):
    """A package on its way to the customer."""

    shipment_id: str = auto(identifier=True)
    origin: str = field(max_length=50)
    destination: str = field(max_length=50)
    weight: float = field(min_value=0.1)
    status: str = field(max_length=20, default="created")
    tracking_number: str | None = field(max_length=50, default=None)
    carrier: str | None = field(max_length=50, default=None)
    created_at: datetime | None = None
    delivered_at: datetime | None = None
    cancelled_at: datetime | None = None
    cancel_reason: str | None = field(max_length=200, default=None)

    def create(self):
        self.status = "created"
        self.created_at = datetime.now(UTC)

    def update_tracking(self, tracking_number: str, carrier: str):
        if self.status not in ("created", "in_transit"):
            raise InvalidStateError(
                f"Cannot update tracking for '{self.status}' shipment"
            )
        self.tracking_number = tracking_number
        self.carrier = carrier
        self.status = "in_transit"

    def deliver(self):
        if self.status != "in_transit":
            raise InvalidStateError(
                f"Cannot deliver shipment in '{self.status}' status"
            )
        self.status = "delivered"
        self.delivered_at = datetime.now(UTC)

    def cancel(self, reason: str):
        if self.status in ("delivered", "cancelled"):
            raise InvalidStateError(f"Cannot cancel shipment in '{self.status}' status")
        self.status = "cancelled"
        self.cancelled_at = datetime.now(UTC)
        self.cancel_reason = reason


class CreateShipment(Command, part_of="Shipment"):
    """A request to create a new shipment."""

    shipment_id: str
    origin: str = field(max_length=50)
    destination: str = field(max_length=50)
    weight: float = field(min_value=0.1)


class UpdateTracking(Command, part_of="Shipment"):
    """A request to record a shipment's carrier and tracking number."""

    shipment_id: str
    tracking_number: str = field(max_length=50)
    carrier: str = field(max_length=50)


class DeliverShipment(Command, part_of="Shipment"):
    """A request to mark a shipment as delivered."""

    shipment_id: str


class CancelShipment(Command, part_of="Shipment"):
    """A request to cancel a shipment."""

    shipment_id: str
    reason: str = field(max_length=200)


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    """Handles the commands that change a Shipment."""

    @handle(CreateShipment)
    def handle_create(self, command: CreateShipment):
        shipment = Shipment(
            shipment_id=command.shipment_id,
            origin=command.origin,
            destination=command.destination,
            weight=command.weight,
        )
        shipment.create()
        current_domain.repository_for(Shipment).add(shipment)
        return shipment.shipment_id

    @handle(UpdateTracking)
    def handle_update_tracking(self, command: UpdateTracking):
        shipment = current_domain.repository_for(Shipment).get(command.shipment_id)
        shipment.update_tracking(
            tracking_number=command.tracking_number,
            carrier=command.carrier,
        )
        current_domain.repository_for(Shipment).add(shipment)
        return shipment.shipment_id

    @handle(DeliverShipment)
    def handle_deliver(self, command: DeliverShipment):
        shipment = current_domain.repository_for(Shipment).get(command.shipment_id)
        shipment.deliver()
        current_domain.repository_for(Shipment).add(shipment)
        return shipment.shipment_id

    @handle(CancelShipment)
    def handle_cancel(self, command: CancelShipment):
        shipment = current_domain.repository_for(Shipment).get(command.shipment_id)
        shipment.cancel(reason=command.reason)
        current_domain.repository_for(Shipment).add(shipment)
        return shipment.shipment_id


class CreateShipmentRequest(BaseModel):
    shipment_id: str
    origin: str
    destination: str
    weight: float


class UpdateTrackingRequest(BaseModel):
    tracking_number: str
    carrier: str


class CancelShipmentRequest(BaseModel):
    reason: str


router = APIRouter(prefix="/shipments", tags=["shipments"])


@router.post("", status_code=201)
def create_shipment(body: CreateShipmentRequest):
    """Create a new shipment."""
    command = CreateShipment(
        shipment_id=body.shipment_id,
        origin=body.origin,
        destination=body.destination,
        weight=body.weight,
    )
    result = current_domain.process(command, asynchronous=False)
    return {"shipment_id": result, "status": "created"}


@router.put("/{shipment_id}/tracking")
def update_tracking(shipment_id: str, body: UpdateTrackingRequest):
    """Record a shipment's carrier and tracking number."""
    command = UpdateTracking(
        shipment_id=shipment_id,
        tracking_number=body.tracking_number,
        carrier=body.carrier,
    )
    result = current_domain.process(command, asynchronous=False)
    return {"shipment_id": result, "status": "in_transit"}


@router.put("/{shipment_id}/deliver")
def deliver_shipment(shipment_id: str):
    """Mark a shipment as delivered."""
    command = DeliverShipment(shipment_id=shipment_id)
    result = current_domain.process(command, asynchronous=False)
    return {"shipment_id": result, "status": "delivered"}


@router.put("/{shipment_id}/cancel")
def cancel_shipment(shipment_id: str, body: CancelShipmentRequest):
    """Cancel a shipment."""
    command = CancelShipment(shipment_id=shipment_id, reason=body.reason)
    result = current_domain.process(command, asynchronous=False)
    return {"shipment_id": result, "status": "cancelled"}


def create_app(domain: Domain) -> FastAPI:
    """Build the FastAPI app for an initialized domain."""
    app = FastAPI(title="Shipments")
    app.add_middleware(DomainContextMiddleware, route_domain_map={"/": domain})
    register_exception_handlers(app)
    app.include_router(router)
    return app


domain.init()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(create_app(domain), host="127.0.0.1", port=8000)
