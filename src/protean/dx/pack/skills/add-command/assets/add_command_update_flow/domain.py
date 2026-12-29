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

from protean import Aggregate, Command, CommandHandler, Domain, current_domain, handle
from protean.fields import auto, field

domain = Domain()


class Reservation(Aggregate):
    """A hotel reservation."""

    reservation_id: str = auto(identifier=True)
    guest_name: str = field(max_length=200)
    room_type: str = field(max_length=50)
    status: str = field(max_length=20, default="confirmed")
    cancel_reason: str | None = field(max_length=200, default=None)

    def cancel(self, reason: str):
        if self.status == "cancelled":
            raise ValueError("Reservation is already cancelled")
        if self.status == "checked_in":
            raise ValueError("Cannot cancel after check-in")
        self.status = "cancelled"
        self.cancel_reason = reason


class MakeReservation(Command, part_of="Reservation"):
    """A request to make a new reservation."""

    reservation_id: str
    guest_name: str = field(max_length=200)
    room_type: str = field(max_length=50)


class CancelReservation(Command, part_of="Reservation"):
    """A request to cancel an existing reservation."""

    reservation_id: str
    reason: str = field(max_length=200)


class ReservationCommandHandler(CommandHandler, part_of=Reservation):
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


domain.init()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host="127.0.0.1", port=8000)
