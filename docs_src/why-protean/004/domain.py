from protean import Aggregate, Domain, Event, apply
from protean.fields import Float, Identifier

domain = Domain()


# --8<-- [start:event_sourced]
class AccountOpened(Event, part_of="Account"):
    account_id: Identifier(required=True)


class Deposited(Event, part_of="Account"):
    amount: Float(required=True)


class Account(Aggregate, event_sourced=True):
    balance: Float(default=0.0)

    @apply
    def opened(self, event: AccountOpened):
        self.id = event.account_id

    @apply
    def deposited(self, event: Deposited):
        self.balance += event.amount


# --8<-- [end:event_sourced]

domain.init()
