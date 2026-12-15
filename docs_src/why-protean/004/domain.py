from protean import Aggregate, Domain, Event, apply
from protean.fields import Float

domain = Domain()


# --8<-- [start:event_sourced]
class Deposited(Event, part_of="Account"):
    amount: Float(required=True)


class Account(Aggregate, event_sourced=True):
    balance: Float(default=0.0)

    @apply
    def deposited(self, event: Deposited):
        self.balance += event.amount


# --8<-- [end:event_sourced]

domain.init()
