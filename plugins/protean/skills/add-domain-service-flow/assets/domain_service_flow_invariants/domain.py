"""Reserve and release a room through a domain service with pre and post invariants.

Usage:
    from domain_service_flow_invariants.domain import (
        ReleaseRoom,
        ReserveRoom,
        Requester,
        Room,
        domain,
    )

    with domain.domain_context():
        domain.repository_for(Room).add(Room(room_id="R-1", name="Oak", capacity=8))
        domain.repository_for(Requester).add(
            Requester(requester_id="P-1", name="Ann", authorization_level=2)
        )

        domain.process(
            ReserveRoom(reservation_id="RES-1", room_id="R-1", requester_id="P-1")
        )
        # Room R-1 is reserved by P-1, and P-1 lists reservation RES-1.

        domain.process(ReleaseRoom(room_id="R-1", reservation_id="RES-1"))
        # Room R-1 is available, and P-1 has no active reservations.
"""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    DomainService,
    Event,
    EventHandler,
    current_domain,
    handle,
    invariant,
)
from protean.exceptions import ValidationError
from protean.fields import Identifier, Integer, List, String

domain = Domain()

# Sync processing runs the whole flow in this process. No broker or server is
# needed. The room's unit of work delivers RoomReserved on commit.
# ``current_domain.process`` runs the RecordReservation handler immediately.
domain.config["event_processing"] = "sync"
domain.config["command_processing"] = "sync"


class RoomReserved(Event, part_of="Room"):
    """Raised when a room is reserved."""

    reservation_id: Identifier(required=True)
    room_id: Identifier(required=True)
    requester_id: Identifier(required=True)


class RoomReleased(Event, part_of="Room"):
    """Raised when a reservation ends and the room is free again."""

    reservation_id: Identifier(required=True)
    room_id: Identifier(required=True)
    requester_id: Identifier(required=True)


class Room(Aggregate):
    """A meeting room that one requester reserves at a time."""

    room_id: Identifier(identifier=True)
    name: String(required=True, max_length=100)
    capacity: Integer(required=True)
    status: String(default="available")
    reserved_by: Identifier()
    reservation_id: Identifier()

    def reserve(self, reservation_id, requester_id):
        self.status = "reserved"
        self.reserved_by = requester_id
        self.reservation_id = reservation_id
        self.raise_(
            RoomReserved(
                reservation_id=reservation_id,
                room_id=self.room_id,
                requester_id=requester_id,
            )
        )

    def release(self):
        self.raise_(
            RoomReleased(
                reservation_id=self.reservation_id,
                room_id=self.room_id,
                requester_id=self.reserved_by,
            )
        )
        self.status = "available"
        self.reserved_by = None
        self.reservation_id = None


class Requester(Aggregate):
    """A person who reserves meeting rooms."""

    requester_id: Identifier(identifier=True)
    name: String(required=True, max_length=100)
    authorization_level: Integer(default=1)
    # Two lists keep the active count right even when RoomReleased arrives
    # before RoomReserved.
    reservation_ids: List(content_type=String)
    released_reservation_ids: List(content_type=String)

    def record_reservation(self, reservation_id):
        self.reservation_ids = [*self.reservation_ids, reservation_id]

    def record_release(self, reservation_id):
        self.released_reservation_ids = [
            *self.released_reservation_ids,
            reservation_id,
        ]

    def active_reservation_count(self):
        return len(set(self.reservation_ids) - set(self.released_reservation_ids))


MAX_RESERVATIONS_PER_REQUESTER = 3


class ReserveRoomService(DomainService, part_of=[Room, Requester]):
    """Reserve a meeting room for a requester."""

    def __init__(self, room, requester, reservation_id):
        self.room = room
        self.requester = requester
        self.reservation_id = reservation_id

    @invariant.pre
    def reservation_id_must_be_new(self):
        # The requester counts reservations by id, so a reused id would hold a
        # second room without counting toward the limit.
        seen = {
            *self.requester.reservation_ids,
            *self.requester.released_reservation_ids,
        }
        if self.reservation_id in seen:
            raise ValidationError({"_service": ["Reservation id is already in use"]})

    @invariant.pre
    def room_must_be_available(self):
        if self.room.status != "available":
            raise ValidationError(
                {"_service": ["Room is not available for reservation"]}
            )

    @invariant.pre
    def requester_must_have_authorization(self):
        if self.requester.authorization_level < 2:
            raise ValidationError(
                {"_service": ["Insufficient authorization level for room reservation"]}
            )

    @invariant.pre
    def requester_must_not_exceed_max_reservations(self):
        active = self.requester.active_reservation_count()
        if active >= MAX_RESERVATIONS_PER_REQUESTER:
            raise ValidationError({"_service": ["Maximum reservation limit reached"]})

    @invariant.post
    def room_must_be_reserved_by_requester(self):
        if self.room.reserved_by != self.requester.requester_id:
            raise ValidationError(
                {"_service": ["Room reservation was not properly recorded"]}
            )

    def __call__(self):
        self.room.reserve(self.reservation_id, self.requester.requester_id)


class ReserveRoom(Command, part_of="Room"):
    """Reserve a room."""

    reservation_id: Identifier(required=True)
    room_id: Identifier(required=True)
    requester_id: Identifier(required=True)


class RecordReservation(Command, part_of="Requester"):
    """Record a reservation on the Requester."""

    requester_id: Identifier(required=True)
    reservation_id: Identifier(required=True)


class ReleaseRoom(Command, part_of="Room"):
    """End a reservation and free the room."""

    room_id: Identifier(required=True)
    reservation_id: Identifier(required=True)


class RecordRelease(Command, part_of="Requester"):
    """Record on the Requester that one of its reservations ended."""

    requester_id: Identifier(required=True)
    reservation_id: Identifier(required=True)


class RoomCommandHandler(CommandHandler, part_of=Room):
    @handle(ReserveRoom)
    def reserve(self, command: ReserveRoom):
        room_repo = current_domain.repository_for(Room)
        room = room_repo.get(command.room_id)
        requester = current_domain.repository_for(Requester).get(command.requester_id)

        ReserveRoomService(room, requester, command.reservation_id)()

        room_repo.add(room)

    @handle(ReleaseRoom)
    def release(self, command: ReleaseRoom):
        repo = current_domain.repository_for(Room)
        room = repo.get(command.room_id)
        if room.reservation_id != command.reservation_id:
            # This reservation already ended, so there is nothing to release.
            return
        room.release()
        repo.add(room)


class RequesterCommandHandler(CommandHandler, part_of=Requester):
    @handle(RecordReservation)
    def record(self, command: RecordReservation):
        repo = current_domain.repository_for(Requester)
        requester = repo.get(command.requester_id)
        if command.reservation_id in requester.reservation_ids:
            # Already applied. A redelivered RoomReserved reissues
            # RecordReservation, and recording it again would count it twice.
            return
        requester.record_reservation(command.reservation_id)
        repo.add(requester)

    @handle(RecordRelease)
    def record_release(self, command: RecordRelease):
        repo = current_domain.repository_for(Requester)
        requester = repo.get(command.requester_id)
        if command.reservation_id in requester.released_reservation_ids:
            return
        requester.record_release(command.reservation_id)
        repo.add(requester)


class RecordRequesterReservation(EventHandler, part_of=Room):
    """Issues RecordReservation and RecordRelease to the Requester."""

    @handle(RoomReserved)
    def on_room_reserved(self, event: RoomReserved):
        current_domain.process(
            RecordReservation(
                requester_id=event.requester_id,
                reservation_id=event.reservation_id,
            )
        )

    @handle(RoomReleased)
    def on_room_released(self, event: RoomReleased):
        current_domain.process(
            RecordRelease(
                requester_id=event.requester_id,
                reservation_id=event.reservation_id,
            )
        )


domain.init()
