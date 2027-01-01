# --8<-- [start:full]
from datetime import date

from protean import Aggregate, Domain, Entity, Event
from protean.exceptions import ObjectNotFoundError
from protean.fields import auto, field

domain = Domain()

type HoldId = str
type PatronId = str


class Patron(Aggregate):
    patron_id: PatronId = auto(identifier=True)
    name: str = field(max_length=50)
    status: str = field(choices=["ACTIVE", "INACTIVE"], default="ACTIVE")
    holds: list["Hold"] = field(default_factory=list)

    def cancel_hold(self, hold_id):
        hold = next((hold for hold in self.holds if hold.hold_id == hold_id), None)
        if hold is None:
            raise ObjectNotFoundError(f"No hold with id {hold_id}")
        hold.cancel_hold()


class HoldCanceled(Event, part_of="Patron"):
    hold_id: HoldId
    book_id: str
    patron_id: PatronId
    canceled_on: date = field(default_factory=date.today)


class Hold(Entity, part_of="Patron"):
    hold_id: HoldId = auto(identifier=True)
    book_id: str
    status: str = field(choices=["ACTIVE", "EXPIRED", "CANCELLED"], default="ACTIVE")
    placed_on: date = field(default_factory=date.today)

    def cancel_hold(self):
        self.status = "CANCELLED"
        self.raise_(
            HoldCanceled(
                hold_id=self.hold_id,
                book_id=self.book_id,
                patron_id=self._owner.patron_id,  # (1)
            )
        )


# --8<-- [end:full]

domain.init()
