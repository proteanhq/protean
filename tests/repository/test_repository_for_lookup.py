"""Tests for the repository that ``domain.repository_for`` returns or refuses."""

import pytest

from protean import (
    Aggregate,
    Command,
    Event,
    EventSourcedRepository,
    Repository,
    ValueObject,
)
from protean.exceptions import ConfigurationError


class Account(Aggregate):
    name: str


class AccountRepository(Repository, part_of="Account"):
    pass


class Ledger(Aggregate, event_sourced=True):
    name: str


class LedgerRepository(EventSourcedRepository, part_of="Ledger"):
    pass


class Money(ValueObject):
    currency: str


class OpenAccount(Command, part_of=Account):
    name: str


class AccountOpened(Event, part_of=Account):
    name: str


def test_a_string_part_of_repository_fails_before_init(test_domain):
    test_domain.register(Account)
    test_domain.register(AccountRepository)

    with pytest.raises(AttributeError):
        test_domain.repository_for(Account)

    test_domain.init(traverse=False)
    assert type(test_domain.repository_for(Account)) is AccountRepository


def test_a_string_part_of_event_sourced_repository_is_found_after_init(test_domain):
    test_domain.register(Ledger)
    test_domain.register(LedgerRepository)

    generated = type(test_domain.repository_for(Ledger))
    assert issubclass(generated, EventSourcedRepository)
    assert generated is not LedgerRepository

    test_domain.init(traverse=False)
    assert type(test_domain.repository_for(Ledger)) is LedgerRepository


@pytest.mark.parametrize("element_cls", [Money, OpenAccount, AccountOpened])
def test_an_element_with_no_database_is_refused(test_domain, element_cls):
    test_domain.register(Account)
    test_domain.register(element_cls)
    test_domain.init(traverse=False)

    with pytest.raises(ConfigurationError, match="No provider configured"):
        test_domain.repository_for(element_cls)
