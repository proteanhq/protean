from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain(name="CorrectingEvents")


class Order(Aggregate):
    order_id: str = auto(identifier=True)


# --8<-- [start:correcting_event]
# NEVER do this:
# event_store.update(event_id, corrected_data)


# Instead, raise a correcting event:
class OrderTotalCorrected(Event, part_of=Order):
    order_id: str
    old_total: float
    new_total: float
    correction_reason: str


# --8<-- [end:correcting_event]

domain.init()
