import pytest

from protean import Aggregate, Entity, Event
from protean.exceptions import IncorrectUsageError
from protean.fields import HasMany, HasOne, String


class User(Aggregate):
    email: String()
    name: String()
    account = HasOne("Account")
    addresses = HasMany("Address")


class Account(Entity):
    password_hash: String()


class Address(Entity):
    street: String()
    city: String()
    state: String()
    postal_code: String()


def test_events_cannot_hold_associations():
    with pytest.raises(
        IncorrectUsageError,
        match="Field `account` of `UserRegistered` is a `HasOne` field of `Account`. An event holds no entity or aggregate.",
    ):

        class UserRegistered(Event):
            email: String()
            name: String()
            account = HasOne(Account)
