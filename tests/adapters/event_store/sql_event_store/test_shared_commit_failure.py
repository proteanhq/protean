"""A failed relational commit applies a command once on a SQL event store.

A store that shares ``default`` joins the Unit of Work's transaction, so a
failed relational commit rolls the events back and raises. A retry then applies
the command once, and the store may hold an event-sourced aggregate and a
state-based one in one Unit of Work. A store with its own ``database_uri``
commits each append on its own connection, as the memory store does.
"""

from pathlib import Path
from typing import Any

import pytest

from protean import Domain
from protean.core import unit_of_work
from protean.core.aggregate import BaseAggregate, apply
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.projection import BaseProjection
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import IncorrectUsageError, TransactionError
from protean.fields import Identifier, Integer, String
from protean.utils.globals import current_domain
from protean.utils.mixins import handle

from .conftest import BACKENDS, row_count, sqlite_uri


class Opened(BaseEvent):
    account_id = Identifier(required=True)


class Deposited(BaseEvent):
    account_id = Identifier(required=True)
    amount = Integer(required=True)


class Account(BaseAggregate):
    balance = Integer(default=0)

    @apply
    def on_opened(self, event: Opened) -> None:
        self.id = event.account_id
        self.balance = 0

    @apply
    def on_deposited(self, event: Deposited) -> None:
        self.balance += event.amount


class Customer(BaseAggregate):
    name = String(max_length=50)


class Deposit(BaseCommand):
    account_id = Identifier(required=True)
    amount = Integer(required=True)


class AccountHandler(BaseCommandHandler):
    @handle(Deposit)
    def deposit(self, command: Deposit) -> None:
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.raise_(Deposited(account_id=account.id, amount=command.amount))
        repo.add(account)


class Balance(BaseProjection):
    account_id = Identifier(identifier=True)
    amount = Integer(default=0)


class BalanceUpdater(BaseEventHandler):
    @handle(Deposited)
    def record(self, event: Deposited) -> None:
        current_domain.repository_for(Balance).add(
            Balance(account_id=event.account_id, amount=event.amount)
        )


def register(domain: Domain) -> None:
    domain.register(Account, event_sourced=True)
    domain.register(Opened, part_of=Account)
    domain.register(Deposited, part_of=Account)
    domain.register(Deposit, part_of=Account)
    domain.register(AccountHandler, part_of=Account)
    domain.register(Customer)


def register_with_balance(domain: Domain) -> None:
    register(domain)
    domain.register(Balance)
    domain.register(BalanceUpdater, part_of=Account)


def fail_once(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Make the next relational commit raise and return the list of failures."""
    real_commit_sessions = unit_of_work._commit_sessions
    failures: list[str] = []

    def commit_sessions(uow: Any) -> None:
        if not failures:
            failures.append("failed")
            raise RuntimeError("relational commit failed")
        real_commit_sessions(uow)

    monkeypatch.setattr(unit_of_work, "_commit_sessions", commit_sessions)
    return failures


def open_account(domain: Domain) -> None:
    account = Account(id="acc-1")
    account.raise_(Opened(account_id="acc-1"))
    with UnitOfWork():
        domain.repository_for(Account).add(account)


def stream_types(domain: Domain) -> list[str]:
    store = domain.event_store._require_adapter()
    return [
        row["type"].split(".")[-2]
        for row in store.get_stream_messages(f"{Account.meta_.stream_category}-acc-1")
    ]


@pytest.mark.no_test_domain
@pytest.mark.parametrize("backend", BACKENDS)
class TestASharedStore:
    def test_a_retried_command_applies_once_after_a_failed_commit(
        self, make_shared_domain, monkeypatch
    ):
        domain = make_shared_domain(register)
        open_account(domain)
        fail_once(monkeypatch)

        with pytest.raises(TransactionError):
            domain.process(Deposit(account_id="acc-1", amount=10))
        domain.process(Deposit(account_id="acc-1", amount=10))

        assert stream_types(domain) == ["Opened", "Deposited"]
        assert domain.repository_for(Account).get("acc-1").balance == 10

    def test_an_event_sourced_and_a_state_based_aggregate_commit_together(
        self, make_shared_domain
    ):
        domain = make_shared_domain(register)
        open_account(domain)

        with UnitOfWork():
            repo = domain.repository_for(Account)
            account = repo.get("acc-1")
            account.raise_(Deposited(account_id="acc-1", amount=10))
            repo.add(account)
            domain.repository_for(Customer).add(Customer(name="Jane"))

        assert stream_types(domain) == ["Opened", "Deposited"]
        assert row_count(domain, "customer") == 1


@pytest.mark.no_test_domain
@pytest.mark.parametrize("backend", [pytest.param("sqlite", marks=pytest.mark.sqlite)])
class TestAStoreOnItsOwnDatabase:
    def test_a_failed_commit_after_the_append_does_not_reach_the_caller(
        self, make_shared_domain, monkeypatch, tmp_path: Path
    ):
        domain = make_shared_domain(
            register_with_balance,
            event_store={"provider": "sql", "database_uri": sqlite_uri(tmp_path)},
            server={"default_subscription_type": "stream"},
        )
        open_account(domain)
        outbox_rows = row_count(domain, "outbox")
        assert outbox_rows == 1
        failures = fail_once(monkeypatch)

        domain.process(Deposit(account_id="acc-1", amount=10))

        assert failures == ["failed"]
        assert stream_types(domain) == ["Opened", "Deposited"]
        assert domain.repository_for(Account).get("acc-1").balance == 10
        # The event handler commits its projection after the failed commit.
        # The failed commit's outbox row stays out of that transaction.
        assert domain.repository_for(Balance).get("acc-1").amount == 10
        assert row_count(domain, "outbox") == outbox_rows

    def test_a_state_based_aggregate_beside_appended_events_is_refused(
        self, make_shared_domain, tmp_path: Path
    ):
        domain = make_shared_domain(
            register,
            event_store={"provider": "sql", "database_uri": sqlite_uri(tmp_path)},
        )
        open_account(domain)

        with pytest.raises(IncorrectUsageError):
            with UnitOfWork():
                repo = domain.repository_for(Account)
                account = repo.get("acc-1")
                account.raise_(Deposited(account_id="acc-1", amount=10))
                repo.add(account)
                domain.repository_for(Customer).add(Customer(name="Jane"))

        assert stream_types(domain) == ["Opened"]
        assert row_count(domain, "customer") == 0
