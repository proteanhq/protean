from vendor import utc_now

from protean import (
    Aggregate,
    Command,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.fields import Date, DateTime

FLAG = True


class Order(Aggregate):
    placed_on = Date(auto_now_add=True)
    placed_at = DateTime(auto_now_add=True)
    updated_at = DateTime(auto_now=True)
    defaulted_at = DateTime(auto_now_add=True, default=utc_now)
    kept_at = DateTime(auto_now=False, auto_now_add=False, identifier=False)
    both_at = DateTime(auto_now=True, auto_now_add=True)
    unsure_at = DateTime(auto_now=FLAG)
    named_at = DateTime(auto_now_add=True, error_messages={"required": "Give a time"})


class PlaceOrder(Command):
    sent_at = DateTime(auto_now_add=True)


class OrderPlaced(Event):
    sent_at = DateTime(auto_now_add=True)
    saved_at = DateTime(auto_now=True)


class FindOrder(Query):
    sent_at = DateTime(auto_now_add=True)


class Note(ValueObject):
    noted_at = DateTime(auto_now_add=True)


class Fulfilment(ProcessManager):
    opened_at = DateTime(auto_now_add=True)
    touched_at = DateTime(auto_now=True)


class CachedView(Projection, cache="default"):
    seen_at = DateTime(auto_now_add=True)
    changed_at = DateTime(auto_now=True)


class StoredView(Projection):
    seen_at = DateTime(auto_now_add=True)
    changed_at = DateTime(auto_now=True)


class UncachedView(Projection, cache=None):
    seen_at = DateTime(auto_now_add=True)
