# --8<-- [start:full]
from datetime import UTC, datetime
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


def utc_now():
    return datetime.now(UTC)


class AccountType(Enum):
    SAVINGS = "SAVINGS"
    CURRENT = "CURRENT"


class Account(Aggregate):
    account_number: int = field(unique=True)
    account_type: AccountType
    balance: float = 0.0
    opened_at: datetime = field(default_factory=utc_now)


# --8<-- [end:full]

domain.init()
