from protean import Event
from protean.fields import DateTime


class OrderPlaced(Event):
    sent_at = DateTime(auto_now=True)
