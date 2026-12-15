# --8<-- [start:full]
from datetime import UTC, datetime
from enum import Enum

from protean import Aggregate, Domain
from protean.fields import DateTime, Float, Integer, String

domain = Domain()


def utc_now():
    return datetime.now(UTC)


class AccountType(Enum):
    SAVINGS = "SAVINGS"
    CURRENT = "CURRENT"


class Account(Aggregate):
    account_number: Integer(required=True, unique=True)
    account_type: String(required=True, max_length=7, choices=AccountType)
    balance: Float(default=0.0)
    opened_at: DateTime(default=utc_now)


# --8<-- [end:full]

domain.init()
