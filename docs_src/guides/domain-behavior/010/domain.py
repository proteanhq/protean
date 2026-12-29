# --8<-- [start:full]
from datetime import date

from protean import Aggregate, Domain, Entity, Event
from protean.fields import Date, field

domain = Domain()


class Patron(Aggregate):
    name: str = field(max_length=50)
    status: str = field(choices=["ACTIVE", "INACTIVE"], default="ACTIVE")
    holds: list["Hold"] = field(default_factory=list)

    def cancel_hold(self, hold_id):
        self.get_one_from_holds(id=hold_id).cancel_hold()


class HoldCanceled(Event, part_of="Patron"):
    hold_id: str
    book_id: str
    patron_id: str
    canceled_on: Date(default=date.today())


class Hold(Entity, part_of="Patron"):
    book_id: str
    status: str = field(choices=["ACTIVE", "EXPIRED", "CANCELLED"], default="ACTIVE")
    placed_on: Date(default=date.today())

    def cancel_hold(self):
        self.status = "CANCELLED"
        self.raise_(
            HoldCanceled(
                hold_id=self.id,
                book_id=self.book_id,
                patron_id=self._owner.id,  # (1)
            )
        )


# --8<-- [end:full]

domain.init()
