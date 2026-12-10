"""A store that shares ``default`` keeps a failed commit's appends out of the stream.

The append joins the Unit of Work's transaction, so a failed relational commit
rolls the events back and raises. A retry then applies the command once. The
store may hold an event-sourced aggregate and a state-based one in one Unit of
Work.
"""

from typing import Any

import pytest

from protean import Domain
from protean.core import unit_of_work
from protean.core.aggregate import BaseAggregate, apply
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import TransactionError
from protean.fields import Identifier, Integer, String
from protean.utils.globals import current_domain
from protean.utils.mixins import handle

from .conftest import BACKENDS, row_count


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


def register(domain: Domain) -> None:
    domain.register(Account, event_sourced=True)
    domain.register(Opened, part_of=Account)
    domain.register(Deposited, part_of=Account)
    domain.register(Deposit, part_of=Account)
    domain.register(AccountHandler, part_of=Account)
    domain.register(Customer)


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

        real_commit_sessions = unit_of_work._commit_sessions
        failures: list[str] = []

        def commit_sessions(uow: Any) -> None:
            if not failures:
                failures.append("failed")
                raise RuntimeError("relational commit failed")
            real_commit_sessions(uow)

        monkeypatch.setattr(unit_of_work, "_commit_sessions", commit_sessions)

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
