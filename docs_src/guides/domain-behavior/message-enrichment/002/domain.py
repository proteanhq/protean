from protean import Aggregate, Domain, Event
from protean.fields import auto

domain = Domain()

type AccountId = str


class AccountOpened(Event, part_of="Account"):
    account_id: AccountId


class Account(Aggregate):
    account_id: AccountId = auto(identifier=True)

    def open(self):
        self.raise_(AccountOpened(account_id=self.account_id))


# --8<-- [start:fifo]
@domain.event_enricher
def add_user(event, aggregate):
    return {"source": "user-enricher", "user_id": "u-123"}


@domain.event_enricher
def add_tenant(event, aggregate):
    return {"source": "tenant-enricher", "tenant_id": "t-456"}


# Result: {"source": "tenant-enricher", "user_id": "u-123", "tenant_id": "t-456"}
# --8<-- [end:fifo]

domain.init()
