"""A command applies once when the relational commit fails after the append.

The memory event store commits each append on its own connection. Once every
append succeeds, a failure of the relational commit is logged and the Unit of
Work finishes as a successful commit. A Unit of Work that would append events
of an event-sourced aggregate beside another database write is refused before
anything is appended.
"""

import asyncio
import logging
from typing import Any

import pytest

from protean.core import unit_of_work
from protean.core.aggregate import BaseAggregate, apply
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.projection import BaseProjection
from protean.core.subscriber import BaseSubscriber
from protean.core.unit_of_work import UnitOfWork, run_after_commit
from protean.exceptions import (
    ExpectedVersionError,
    IncorrectUsageError,
    TransactionError,
)
from protean.fields import Identifier, Integer, String
from protean.server import Engine
from protean.utils.globals import current_domain
from protean.utils.mixins import handle
from protean.utils.outbox import reconcile_outbox
from protean.utils.query import Q
from tests.shared import provider_adapter
from tests.unit_of_work.test_run_after_commit import DictRedis


class Opened(BaseEvent):
    account_id = Identifier(required=True)


class Deposited(BaseEvent):
    account_id = Identifier(required=True)
    amount = Integer(required=True)


class Account(BaseAggregate):
    account_id = Identifier(identifier=True)
    balance = Integer(default=0)

    @classmethod
    def open(cls, account_id: str) -> "Account":
        account = cls(account_id=account_id)
        account.raise_(Opened(account_id=account_id))
        return account

    def deposit(self, amount: int) -> None:
        self.raise_(Deposited(account_id=self.account_id, amount=amount))

    @apply
    def opened(self, event: Opened) -> None:
        self.account_id = event.account_id
        self.balance = 0

    @apply
    def deposited(self, event: Deposited) -> None:
        self.balance += event.amount


class Renamed(BaseEvent):
    customer_id = Identifier(required=True)


class Customer(BaseAggregate):
    name = String(max_length=50)

    def rename(self, name: str) -> None:
        self.name = name
        self.raise_(Renamed(customer_id=self.id))


class Balance(BaseProjection):
    account_id = Identifier(identifier=True)
    amount = Integer(default=0)


class Deposit(BaseCommand):
    account_id = Identifier(required=True)
    amount = Integer(required=True)


handler_runs: list[str] = []


class AccountHandler(BaseCommandHandler):
    @handle(Deposit)
    def deposit(self, command: Deposit) -> int:
        handler_runs.append(command.account_id)
        repo = current_domain.repository_for(Account)
        account = repo.get(command.account_id)
        account.deposit(command.amount)
        repo.add(account)
        return account.balance


class DepositFromPayment(BaseSubscriber):
    errors: list[Exception] = []

    def __call__(self, payload: dict) -> None:
        current_domain.process(
            Deposit(account_id=payload["account_id"], amount=payload["amount"])
        )

    @classmethod
    def handle_error(cls, exc: Exception, message: dict) -> None:
        cls.errors.append(exc)


class DepositAndRecordPayer(BaseSubscriber):
    errors: list[Exception] = []

    def __call__(self, payload: dict) -> None:
        current_domain.repository_for(Customer).add(Customer(name="Payer"))
        current_domain.process(
            Deposit(account_id=payload["account_id"], amount=payload["amount"])
        )

    @classmethod
    def handle_error(cls, exc: Exception, message: dict) -> None:
        cls.errors.append(exc)


deposits_seen: list[int] = []


class DepositRecorder(BaseEventHandler):
    @handle(Deposited)
    def record(self, event: Deposited) -> None:
        deposits_seen.append(event.amount)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    handler_runs.clear()
    deposits_seen.clear()
    DepositFromPayment.errors = []
    DepositAndRecordPayer.errors = []
    test_domain.register(Account, event_sourced=True)
    test_domain.register(Opened, part_of=Account)
    test_domain.register(Deposited, part_of=Account)
    test_domain.register(Deposit, part_of=Account)
    test_domain.register(AccountHandler, part_of=Account)
    test_domain.register(Customer)
    test_domain.register(Renamed, part_of=Customer)
    test_domain.register(Balance)


@pytest.fixture
def opened_account(test_domain):
    test_domain.init(traverse=False)
    with UnitOfWork():
        test_domain.repository_for(Account).add(Account.open("acc-1"))
    return "acc-1"


def fail_once(monkeypatch, exc: Exception) -> list[Exception]:
    """Make the next relational commit raise ``exc`` and return the raised list."""
    real_commit_sessions = unit_of_work._commit_sessions
    raised: list[Exception] = []

    def commit_sessions(uow: Any) -> None:
        if not raised:
            raised.append(exc)
            raise exc
        real_commit_sessions(uow)

    monkeypatch.setattr(unit_of_work, "_commit_sessions", commit_sessions)
    return raised


def _renamed(customer: Customer) -> Customer:
    customer.name = "Janet"
    return customer


def stream_types(test_domain, account_id: str = "acc-1") -> list[str]:
    messages = test_domain.event_store.read(f"test::account-{account_id}")
    return [message.metadata.headers.type.split(".")[-2] for message in messages]


def balance(test_domain, account_id: str = "acc-1") -> int:
    return test_domain.repository_for(Account).get(account_id).balance


class TestAStoredAppendIsTheCommandsSuccess:
    def test_a_failed_relational_commit_does_not_reach_the_caller(
        self, test_domain, opened_account, monkeypatch, caplog
    ):
        raised = fail_once(monkeypatch, RuntimeError("relational commit failed"))

        with caplog.at_level(logging.ERROR, logger="protean.core.unit_of_work"):
            result = test_domain.process(Deposit(account_id=opened_account, amount=10))

        assert raised, "the relational commit never ran"
        assert result == 10
        assert stream_types(test_domain) == ["Opened", "Deposited"]
        assert balance(test_domain) == 10
        assert [r.message for r in caplog.records] == ["uow.commit_failed"]

    def test_an_expected_version_error_from_the_commit_does_not_rerun_the_handler(
        self, test_domain, opened_account, monkeypatch
    ):
        fail_once(monkeypatch, ExpectedVersionError("conflict after the append"))

        test_domain.process(Deposit(account_id=opened_account, amount=10))

        assert handler_runs == [opened_account]
        assert stream_types(test_domain) == ["Opened", "Deposited"]

    def test_the_idempotency_key_records_the_success(
        self, test_domain, opened_account, monkeypatch
    ):
        test_domain.idempotency_store._redis = DictRedis()
        fail_once(monkeypatch, RuntimeError("relational commit failed"))

        first = test_domain.process(
            Deposit(account_id=opened_account, amount=10), idempotency_key="dep-1"
        )
        second = test_domain.process(
            Deposit(account_id=opened_account, amount=10), idempotency_key="dep-1"
        )

        assert first == 10
        assert second == first
        assert handler_runs == [opened_account]
        assert stream_types(test_domain) == ["Opened", "Deposited"]

    def test_the_idempotency_key_records_the_success_inside_an_outer_unit_of_work(
        self, test_domain, opened_account, monkeypatch
    ):
        # Inside an outer Unit of Work, the success record waits for that
        # Unit of Work's after-commit work, so it runs on the swallowed path.
        test_domain.idempotency_store._redis = DictRedis()
        fail_once(monkeypatch, RuntimeError("relational commit failed"))

        with UnitOfWork():
            first = test_domain.process(
                Deposit(account_id=opened_account, amount=10), idempotency_key="dep-1"
            )
        second = test_domain.process(
            Deposit(account_id=opened_account, amount=10), idempotency_key="dep-1"
        )

        assert first == 10
        assert second == first
        assert handler_runs == [opened_account]
        assert stream_types(test_domain) == ["Opened", "Deposited"]

    def test_reconciliation_rebuilds_the_lost_outbox_row(
        self, test_domain, monkeypatch
    ):
        test_domain.config["server"]["default_subscription_type"] = "stream"
        test_domain.init(traverse=False)
        with UnitOfWork():
            test_domain.repository_for(Account).add(Account.open("acc-1"))
        fail_once(monkeypatch, RuntimeError("relational commit failed"))

        test_domain.process(Deposit(account_id="acc-1", amount=10))

        outbox_repo = test_domain._get_outbox_repo("default")
        assert [r.type for r in outbox_repo.find_unprocessed()] == [Opened.__type__]

        reconcile_outbox(test_domain)

        assert sorted(r.type for r in outbox_repo.find_unprocessed()) == sorted(
            [Opened.__type__, Deposited.__type__]
        )

    def test_a_later_save_of_the_same_instance_appends_nothing(
        self, test_domain, opened_account, monkeypatch
    ):
        fail_once(monkeypatch, RuntimeError("relational commit failed"))
        repo = test_domain.repository_for(Account)

        with UnitOfWork():
            account = repo.get(opened_account)
            account.deposit(10)
            repo.add(account)

        assert account._events == []

        with UnitOfWork():
            repo.add(account)

        assert stream_types(test_domain) == ["Opened", "Deposited"]

    def test_the_unit_of_work_leaves_the_context_stack(
        self, test_domain, opened_account, monkeypatch
    ):
        fail_once(monkeypatch, RuntimeError("relational commit failed"))
        repo = test_domain.repository_for(Account)

        with UnitOfWork() as uow:
            account = repo.get(opened_account)
            account.deposit(10)
            repo.add(account)

        assert unit_of_work._uow_stack.top is None
        assert uow.in_progress is False
        assert uow._sessions == {}

    def test_a_failed_session_close_does_not_reach_the_caller(
        self, test_domain, opened_account, monkeypatch
    ):
        fail_once(monkeypatch, RuntimeError("relational commit failed"))

        def failing_close(session: Any) -> None:
            raise RuntimeError("session close failed")

        monkeypatch.setattr(unit_of_work, "_close_session", failing_close)
        callbacks: list[str] = []
        repo = test_domain.repository_for(Account)

        with UnitOfWork() as uow:
            uow.get_session("default")
            account = repo.get(opened_account)
            account.deposit(10)
            repo.add(account)
            run_after_commit(lambda: callbacks.append("ran"))

        assert callbacks == ["ran"]
        assert uow.in_progress is False
        assert uow._sessions == {}
        assert stream_types(test_domain) == ["Opened", "Deposited"]

    def test_a_failed_session_rollback_does_not_reach_the_caller(
        self, test_domain, opened_account, monkeypatch
    ):
        fail_once(monkeypatch, RuntimeError("relational commit failed"))

        def failing_rollback(session: Any) -> None:
            raise RuntimeError("session rollback failed")

        monkeypatch.setattr(provider_adapter(test_domain), "rollback", failing_rollback)
        callbacks: list[str] = []
        repo = test_domain.repository_for(Account)

        with UnitOfWork() as uow:
            uow.get_session("default")
            account = repo.get(opened_account)
            account.deposit(10)
            repo.add(account)
            run_after_commit(lambda: callbacks.append("ran"))

        assert callbacks == ["ran"]
        assert uow.in_progress is False
        assert uow._sessions == {}
        assert stream_types(test_domain) == ["Opened", "Deposited"]


class TestTheWorkAfterASwallowedFailure:
    def test_an_after_commit_callback_runs(
        self, test_domain, opened_account, monkeypatch
    ):
        fail_once(monkeypatch, RuntimeError("relational commit failed"))
        calls: list[str] = []

        with UnitOfWork():
            repo = test_domain.repository_for(Account)
            account = repo.get(opened_account)
            account.deposit(10)
            repo.add(account)
            run_after_commit(lambda: calls.append("ran"))

        assert calls == ["ran"]

    def test_a_sync_event_handler_runs(self, test_domain, monkeypatch):
        test_domain.register(DepositRecorder, part_of=Account)
        test_domain.init(traverse=False)
        with UnitOfWork():
            test_domain.repository_for(Account).add(Account.open("acc-1"))
        fail_once(monkeypatch, RuntimeError("relational commit failed"))

        test_domain.process(Deposit(account_id="acc-1", amount=10))

        assert deposits_seen == [10]

    def test_a_deferred_command_runs(self, test_domain, opened_account, monkeypatch):
        with UnitOfWork():
            test_domain.repository_for(Account).add(Account.open("acc-2"))
        fail_once(monkeypatch, RuntimeError("relational commit failed"))

        with UnitOfWork():
            repo = test_domain.repository_for(Account)
            account = repo.get(opened_account)
            account.deposit(10)
            repo.add(account)
            test_domain.process(
                Deposit(account_id="acc-2", amount=5), asynchronous=True
            )

        assert balance(test_domain, opened_account) == 10
        assert balance(test_domain, "acc-2") == 5


class TestFailuresTheSuccessRuleDoesNotCover:
    def test_a_state_based_unit_of_work_still_raises(self, test_domain, monkeypatch):
        test_domain.init(traverse=False)
        fail_once(monkeypatch, RuntimeError("relational commit failed"))
        customer = Customer(name="Jane")
        customer.rename("Janet")

        with pytest.raises(TransactionError):
            with UnitOfWork():
                test_domain.repository_for(Customer).add(customer)

        # The event was appended before the relational commit failed.
        assert len(test_domain.event_store.read(f"test::customer-{customer.id}")) == 1

    def test_a_failed_flush_still_raises(
        self, test_domain, opened_account, monkeypatch
    ):
        def failing_flush(uow: Any) -> None:
            raise RuntimeError("flush failed")

        monkeypatch.setattr(unit_of_work, "_flush_sessions", failing_flush)

        with pytest.raises(TransactionError):
            test_domain.process(Deposit(account_id=opened_account, amount=10))

        assert stream_types(test_domain) == ["Opened"]

    def test_a_failed_append_still_raises(
        self, test_domain, opened_account, monkeypatch
    ):
        def failing_append(all_events: Any) -> None:
            raise RuntimeError("append failed")

        monkeypatch.setattr(unit_of_work, "_append_events", failing_append)

        with pytest.raises(TransactionError):
            test_domain.process(Deposit(account_id=opened_account, amount=10))

        assert stream_types(test_domain) == ["Opened"]


class TestTheRefusal:
    def test_a_state_based_aggregate_beside_appended_events_is_refused(
        self, test_domain, opened_account
    ):
        customer = Customer(name="Jane")

        with pytest.raises(IncorrectUsageError) as exc_info:
            with UnitOfWork():
                repo = test_domain.repository_for(Account)
                account = repo.get(opened_account)
                account.deposit(10)
                repo.add(account)
                test_domain.repository_for(Customer).add(customer)

        message = exc_info.value.args[0]
        assert "Event-sourced aggregate `Account`" in message
        assert "aggregate `Customer`" in message
        assert "idempotent=True" not in message
        assert stream_types(test_domain) == ["Opened"]
        assert test_domain.repository_for(Customer)._dao.query.all().items == []

    def test_a_projection_beside_appended_events_is_refused(
        self, test_domain, opened_account
    ):
        with pytest.raises(IncorrectUsageError) as exc_info:
            with UnitOfWork():
                repo = test_domain.repository_for(Account)
                account = repo.get(opened_account)
                account.deposit(10)
                repo.add(account)
                test_domain.repository_for(Balance).add(
                    Balance(account_id=opened_account, amount=10)
                )

        message = exc_info.value.args[0]
        assert "Event-sourced aggregate `Account`" in message
        assert "projection `Balance`" in message
        assert stream_types(test_domain) == ["Opened"]
        assert test_domain.repository_for(Balance)._dao.query.all().items == []

    def test_an_idempotent_subscriber_processing_the_command_is_refused(
        self, test_domain
    ):
        test_domain.register(DepositFromPayment, stream="payments", idempotent=True)
        test_domain.init(traverse=False)
        with UnitOfWork():
            test_domain.repository_for(Account).add(Account.open("acc-1"))
        payload = {
            "account_id": "acc-1",
            "amount": 10,
            "metadata": {"headers": {"id": "billing::payment-1-0"}},
        }

        engine = Engine(domain=test_domain, test_mode=True)
        handled = asyncio.run(
            engine.handle_broker_message(
                DepositFromPayment, payload, message_id="b-1", stream="payments"
            )
        )

        assert handled is False
        assert len(DepositFromPayment.errors) == 1
        error = DepositFromPayment.errors[0]
        assert isinstance(error, IncorrectUsageError)
        message = error.args[0]
        assert "processed-message marker of an `idempotent=True` handler" in message
        assert "Drop `idempotent=True`" in message
        assert "`idempotency_key`" in message
        assert stream_types(test_domain) == ["Opened"]

    @pytest.mark.parametrize(
        "write",
        [
            pytest.param(
                lambda repo, customer: repo.add(_renamed(repo.get(customer.id))),
                id="update",
            ),
            pytest.param(
                lambda repo, customer: repo._dao.delete(customer), id="delete"
            ),
            pytest.param(
                lambda repo, customer: repo._dao.delete_all(), id="delete_all"
            ),
            pytest.param(
                lambda repo, customer: repo._dao.update_all(
                    Q(id=customer.id), {"name": "Janet"}
                ),
                id="update_all",
            ),
            pytest.param(
                lambda repo, customer: repo._dao.delete_top(Q(id=customer.id), 1),
                id="delete_top",
            ),
            pytest.param(
                lambda repo, customer: repo._dao.claim(
                    Q(name="Jane"), {"name": "Janet"}, 1
                ),
                id="claim",
            ),
        ],
    )
    def test_each_kind_of_write_beside_appended_events_is_refused(
        self, test_domain, opened_account, write
    ):
        customer_repo = test_domain.repository_for(Customer)
        customer = Customer(name="Jane")
        customer_repo.add(customer)

        with pytest.raises(IncorrectUsageError) as exc_info:
            with UnitOfWork():
                write(customer_repo, customer)
                repo = test_domain.repository_for(Account)
                account = repo.get(opened_account)
                account.deposit(10)
                repo.add(account)

        assert "aggregate `Customer`" in exc_info.value.args[0]
        assert stream_types(test_domain) == ["Opened"]

    def test_an_event_sourced_aggregate_with_no_event_to_append_beside_a_write_commits(
        self, test_domain, opened_account
    ):
        customer = Customer(name="Jane")

        with UnitOfWork():
            repo = test_domain.repository_for(Account)
            account = repo.get(opened_account)
            account.deposit(10)
            repo.add(account)
            # ``add()`` saves only an aggregate with events. Clearing them
            # leaves a saved aggregate with nothing to append.
            account._events.clear()
            test_domain.repository_for(Customer).add(customer)

        assert test_domain.repository_for(Customer).get(customer.id).name == "Jane"
        assert stream_types(test_domain) == ["Opened"]

    def test_a_marker_beside_another_write_names_both_and_gives_the_advice(
        self, test_domain
    ):
        test_domain.register(DepositAndRecordPayer, stream="payments", idempotent=True)
        test_domain.init(traverse=False)
        with UnitOfWork():
            test_domain.repository_for(Account).add(Account.open("acc-1"))
        payload = {
            "account_id": "acc-1",
            "amount": 10,
            "metadata": {"headers": {"id": "billing::payment-1-0"}},
        }

        engine = Engine(domain=test_domain, test_mode=True)
        asyncio.run(
            engine.handle_broker_message(
                DepositAndRecordPayer, payload, message_id="b-1", stream="payments"
            )
        )

        assert len(DepositAndRecordPayer.errors) == 1
        message = DepositAndRecordPayer.errors[0].args[0]
        assert "aggregate `Customer`" in message
        assert "processed-message marker of an `idempotent=True` handler" in message
        assert "Drop `idempotent=True`" in message

    def test_a_unit_of_work_started_again_forgets_the_earlier_writes(
        self, test_domain, opened_account
    ):
        uow = UnitOfWork()
        uow.start()
        test_domain.repository_for(Customer).add(Customer(name="Jane"))
        uow.commit()

        uow.start()
        repo = test_domain.repository_for(Account)
        account = repo.get(opened_account)
        account.deposit(10)
        repo.add(account)
        uow.commit()

        assert stream_types(test_domain) == ["Opened", "Deposited"]

    def test_a_read_beside_appended_events_commits(self, test_domain, opened_account):
        customer = Customer(name="Jane")
        test_domain.repository_for(Customer).add(customer)

        with UnitOfWork():
            test_domain.repository_for(Customer).get(customer.id)
            repo = test_domain.repository_for(Account)
            account = repo.get(opened_account)
            account.deposit(10)
            repo.add(account)

        assert stream_types(test_domain) == ["Opened", "Deposited"]

    def test_a_write_outside_the_unit_of_work_does_not_count(
        self, test_domain, opened_account
    ):
        customer = Customer(name="Jane")

        with UnitOfWork():
            test_domain.repository_for(Customer)._dao.outside_uow().save(customer)
            repo = test_domain.repository_for(Account)
            account = repo.get(opened_account)
            account.deposit(10)
            repo.add(account)

        assert stream_types(test_domain) == ["Opened", "Deposited"]
        assert test_domain.repository_for(Customer).get(customer.id).name == "Jane"

    def test_events_of_a_write_outside_the_unit_of_work_are_refused(
        self, test_domain, opened_account
    ):
        customer = Customer(name="Jane")

        with pytest.raises(IncorrectUsageError) as exc_info:
            with UnitOfWork():
                customer.rename("Janet")
                test_domain.repository_for(Customer)._dao.outside_uow().save(customer)
                repo = test_domain.repository_for(Account)
                account = repo.get(opened_account)
                account.deposit(10)
                repo.add(account)

        message = exc_info.value.args[0]
        assert "Event-sourced aggregate `Account`" in message
        assert "aggregate `Customer`" in message
        assert stream_types(test_domain) == ["Opened"]

    def test_a_write_without_appended_events_commits(self, test_domain, opened_account):
        customer = Customer(name="Jane")

        with UnitOfWork():
            test_domain.repository_for(Account).get(opened_account)
            test_domain.repository_for(Customer).add(customer)

        assert test_domain.repository_for(Customer).get(customer.id).name == "Jane"
