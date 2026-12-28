from protean import Aggregate, Entity, ValueObject, apply
from protean.fields import Auto as A
from protean.fields import String

NUMBER = A(increment=True)  # INCREMENT_REMOVED


class Order(Aggregate):
    number = A(increment=True)  # INCREMENT_REMOVED
    count: int = 0
    position = A(True)  # INCREMENT_REMOVED
    quoted: "A(increment=True)"  # INCREMENT_REMOVED
    if count == 0:
        nested = A(increment=True)  # INCREMENT_REMOVED


class Invoice(Aggregate):
    quoted_key: "A(identifier=True, increment=True)"  # INCREMENT_REMOVED
    key = A(identifier=True, increment=True)  # INCREMENT_REMOVED


class Ledger(Aggregate, event_sourced=True):
    ledger_number = A(increment=True)  # INCREMENT_REMOVED

    @apply
    def opened(self, event):
        self.ledger_number = event.number


class LedgerLine(Entity, part_of=Ledger):
    quoted_line: "A(increment=True)"  # INCREMENT_REMOVED
    line_number = A(increment=True)  # INCREMENT_REMOVED


class Part(ValueObject):
    part = A(increment=True)  # INCREMENT_REMOVED


first, second = A(increment=True), String()  # INCREMENT_REMOVED
