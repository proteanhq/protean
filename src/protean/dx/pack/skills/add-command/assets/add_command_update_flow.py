"""Cancel an existing Reservation through a command, its handler and a PUT endpoint.

Usage:
    # First create a reservation
    curl -X POST http://localhost:8000/reservations \\
        -H "Content-Type: application/json" \\
        -d '{"reservation_id": "RES-001", "guest_name": "Alice", "room_type": "suite"}'

    # Then cancel it
    curl -X PUT http://localhost:8000/reservations/RES-001/cancel \\
        -H "Content-Type: application/json" \\
        -d '{"reason": "Change of plans"}'
"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from protean import Domain, current_domain, handle
from protean.fields import Identifier, String

domain = Domain()


@domain.aggregate
class Reservation:
    """A hotel reservation."""

    reservation_id: Identifier(identifier=True)
    guest_name: String(required=True, max_length=200)
    room_type: String(required=True)
    status: String(default="confirmed")
    cancel_reason: String()

    def cancel(self, reason: str):
        if self.status == "cancelled":
            raise ValueError("Reservation is already cancelled")
        if self.status == "checked_in":
            raise ValueError("Cannot cancel after check-in")
        self.status = "cancelled"
        self.cancel_reason = reason


@domain.command(part_of="Reservation")
class MakeReservation:
    """A request to make a new reservation."""

    reservation_id: Identifier(required=True)
    guest_name: String(required=True, max_length=200)
    room_type: String(required=True)


@domain.command(part_of="Reservation")
class CancelReservation:
    """A request to cancel an existing reservation."""

    reservation_id: Identifier(required=True)
    reason: String(required=True)


@domain.command_handler(part_of=Reservation)
class ReservationCommandHandler:
    """Handles the commands that create and change a Reservation."""

    @handle(MakeReservation)
    def handle_make_reservation(self, command: MakeReservation):
        reservation = Reservation(
            reservation_id=command.reservation_id,
            guest_name=command.guest_name,
            room_type=command.room_type,
        )
        domain.repository_for(Reservation).add(reservation)
        return reservation.reservation_id

    @handle(CancelReservation)
    def handle_cancel_reservation(self, command: CancelReservation):
        reservation = domain.repository_for(Reservation).get(command.reservation_id)
        reservation.cancel(reason=command.reason)
        domain.repository_for(Reservation).add(reservation)
        return reservation.reservation_id


app = FastAPI(title="Reservation API")


@app.middleware("http")
async def domain_context_middleware(request: Request, call_next):
    """Open a domain context so that endpoints can use `current_domain`."""
    with domain.domain_context():
        response = await call_next(request)
    return response


@app.post("/reservations", status_code=201)
async def make_reservation(request: Request):
    """Make a new reservation."""
    payload = await request.json()

    command = MakeReservation(
        reservation_id=payload["reservation_id"],
        guest_name=payload["guest_name"],
        room_type=payload["room_type"],
    )

    result = current_domain.process(command, asynchronous=False)

    return JSONResponse(
        status_code=201,
        content={"reservation_id": result, "status": "confirmed"},
    )


@app.put("/reservations/{reservation_id}/cancel")
async def cancel_reservation(reservation_id: str, request: Request):
    """Cancel an existing reservation."""
    payload = await request.json()

    command = CancelReservation(
        reservation_id=reservation_id,
        reason=payload["reason"],
    )

    result = current_domain.process(command, asynchronous=False)

    return JSONResponse(
        content={"reservation_id": result, "status": "cancelled"},
    )


if __name__ == "__main__":
    import uvicorn

    domain.init(traverse=False)
    uvicorn.run(app, host="127.0.0.1", port=8000)
