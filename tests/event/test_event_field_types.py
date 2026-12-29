import pytest

from protean import Aggregate, Entity, Event
from protean.exceptions import IncorrectUsageError
from protean.fields import field


class User(Aggregate):
    email: str | None = None
    name: str | None = None
    account: "Account | None" = None
    addresses: list["Address"] = field(default_factory=list)


class Account(Entity):
    password_hash: str | None = None


class Address(Entity):
    street: str | None = None
    city: str | None = None
    state: str | None = None
    postal_code: str | None = None


def test_events_cannot_hold_associations():
    with pytest.raises(
        IncorrectUsageError,
        match="Field `account` of `UserRegistered` names the entity `Account`. An event holds no entity or aggregate.",
    ):

        class UserRegistered(Event):
            email: str | None = None
            name: str | None = None
            account: Account | None = None
