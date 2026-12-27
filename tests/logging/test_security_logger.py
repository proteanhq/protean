import logging

import pytest

from protean import Aggregate, Command, CommandHandler, Event, EventHandler
from protean.core.entity import invariant
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import (
    InvalidOperationError,
    InvalidStateError,
    TransactionError,
    ValidationError,
)
from protean.fields import Identifier, Integer
from protean.utils.globals import current_domain, g
from protean.utils.mixins import handle


class Balance(Aggregate):
    account_id = Identifier(identifier=True)
    amount = Integer(default=0)

    @invariant.post
    def balance_non_negative(self):
        if self.amount < 0:
            raise ValidationError({"amount": ["Balance must be non-negative"]})


class Wallet(Aggregate):
    wallet_id = Identifier(identifier=True)
    amount = Integer(default=0)

    @invariant.post
    def amount_non_negative(self):
        if self.amount < 0:
            raise ValidationError({"amount": ["Amount must be non-negative"]})

    @invariant.post
    def amount_is_even(self):
        if self.amount % 2:
            raise ValidationError({"amount": ["Amount must be even"]})


class Spend(Command, part_of=Wallet):
    wallet_id = Identifier(identifier=True)
    amount = Integer()


class SpendHandler(CommandHandler, part_of=Wallet):
    @handle(Spend)
    def spend(self, command: Spend) -> None:
        wallet = Wallet(wallet_id=command.wallet_id, amount=100)
        wallet.amount = 100 - command.amount


class Debit(Command, part_of=Balance):
    account_id = Identifier(identifier=True)
    amount = Integer()


class DebitHandler(CommandHandler, part_of=Balance):
    @handle(Debit)
    def debit(self, command: Debit) -> None:
        from protean.utils.globals import current_domain

        repo = current_domain.repository_for(Balance)
        balance = Balance(account_id=command.account_id, amount=100)
        balance.amount = 100 - command.amount
        repo.add(balance)


class DebitWithInternalRetry(Command, part_of=Balance):
    account_id = Identifier(identifier=True)
    amount = Integer()


class DebitWithInternalRetryHandler(CommandHandler, part_of=Balance):
    @handle(DebitWithInternalRetry)
    def debit(self, command: DebitWithInternalRetry) -> None:
        from protean.utils.globals import current_domain

        repo = current_domain.repository_for(Balance)
        balance = Balance(account_id=command.account_id, amount=100)
        # The handler catches this ValidationError and retries with a valid
        # value, so the error never reaches the boundary or emits
        # protean.security.validation_failed.
        try:
            balance.amount = -999
        except ValidationError:
            balance.amount = 50
        repo.add(balance)


class RaiseInvalidOperation(Command, part_of=Balance):
    account_id = Identifier(identifier=True)


class RaiseInvalidOperationHandler(CommandHandler, part_of=Balance):
    @handle(RaiseInvalidOperation)
    def do_raise(self, command: RaiseInvalidOperation) -> None:
        raise InvalidOperationError("operation not allowed")


class RaiseInvalidState(Command, part_of=Balance):
    account_id = Identifier(identifier=True)


class RaiseInvalidStateHandler(CommandHandler, part_of=Balance):
    @handle(RaiseInvalidState)
    def do_raise(self, command: RaiseInvalidState) -> None:
        raise InvalidStateError("state conflict")


class Account(Aggregate):
    account_id = Identifier(identifier=True)

    def open(self) -> None:
        self.raise_(AccountOpened(account_id=self.account_id))


class AccountOpened(Event, part_of=Account):
    account_id = Identifier()


class OpenAccount(Command, part_of=Account):
    account_id = Identifier(identifier=True)


class OpenAccountHandler(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def open_account(self, command: OpenAccount) -> None:
        account = Account(account_id=command.account_id)
        account.open()
        current_domain.repository_for(Account).add(account)


class OverdrawOnOpen(EventHandler, part_of=Account):
    @handle(AccountOpened)
    def on_opened(self, event: AccountOpened) -> None:
        balance = Balance(account_id=event.account_id, amount=100)
        balance.amount = -1


class InvalidOperationOnOpen(EventHandler, part_of=Account):
    @handle(AccountOpened)
    def on_opened(self, event: AccountOpened) -> None:
        raise InvalidOperationError("operation not allowed")


class InvalidStateOnOpen(EventHandler, part_of=Account):
    @handle(AccountOpened)
    def on_opened(self, event: AccountOpened) -> None:
        raise InvalidStateError("state conflict")


class CreateBalanceOnOpen(EventHandler, part_of=Account):
    @handle(AccountOpened)
    def on_opened(self, event: AccountOpened) -> None:
        balance = Balance(account_id=event.account_id, amount=100)
        current_domain.repository_for(Balance).add(balance)


class TestInvariantFailureLogged:
    def test_invariant_failure_emits_warning_during_handler(self, test_domain, caplog):
        test_domain.register(Balance)
        test_domain.register(Debit)
        test_domain.register(DebitHandler)
        test_domain.init(traverse=False)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(ValidationError):
                test_domain.process(Debit(account_id="acc-1", amount=500))

        invariant_records = [
            r
            for r in caplog.records
            if r.name == "protean.security" and r.getMessage() == "invariant_failed"
        ]
        assert len(invariant_records) > 0, "Expected invariant_failed event"
        rec = invariant_records[0]
        assert rec.levelno == logging.WARNING
        assert getattr(rec, "aggregate", None) == "Balance"
        assert getattr(rec, "aggregate_id", None) == "acc-1"
        assert getattr(rec, "invariant", None)

    def test_invariant_failure_outside_handler_is_not_logged(self, test_domain, caplog):
        test_domain.register(Balance)
        test_domain.init(traverse=False)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(ValidationError):
                balance = Balance(account_id="acc-1", amount=100)
                balance.amount = -50

        invariant_records = [
            r
            for r in caplog.records
            if r.name == "protean.security" and r.getMessage() == "invariant_failed"
        ]
        assert len(invariant_records) == 0, (
            "invariant_failed must not fire outside an active handler context"
        )

    def test_each_failed_invariant_is_logged_once(self, test_domain, caplog):
        test_domain.register(Wallet)
        test_domain.register(Spend)
        test_domain.register(SpendHandler)
        test_domain.init(traverse=False)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(ValidationError):
                test_domain.process(Spend(wallet_id="w-1", amount=101))

        logged = sorted(
            r.invariant
            for r in caplog.records
            if r.name == "protean.security" and r.getMessage() == "invariant_failed"
        )
        assert logged == ["amount_is_even", "amount_non_negative"]

    def test_invariant_failure_includes_correlation(self, test_domain, caplog):
        test_domain.register(Balance)
        test_domain.register(Debit)
        test_domain.register(DebitHandler)
        test_domain.init(traverse=False)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(ValidationError):
                test_domain.process(Debit(account_id="acc-42", amount=500))

        invariant_records = [
            r
            for r in caplog.records
            if r.name == "protean.security" and r.getMessage() == "invariant_failed"
        ]
        assert len(invariant_records) > 0
        # log_security_event sets correlation_id. The value may be empty when no
        # domain message is in scope. The test therefore checks only that the
        # attribute exists.
        for rec in invariant_records:
            assert hasattr(rec, "correlation_id")


class TestValidationFailureAtBoundary:
    def test_validation_failure_at_domain_boundary(self, test_domain, caplog):
        test_domain.register(Balance)
        test_domain.register(Debit)
        test_domain.register(DebitHandler)
        test_domain.init(traverse=False)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(ValidationError):
                test_domain.process(Debit(account_id="acc-1", amount=500))

        boundary_records = [
            r
            for r in caplog.records
            if r.name == "protean.security" and r.getMessage() == "validation_failed"
        ]
        assert len(boundary_records) > 0, "Expected validation_failed at boundary"
        rec = boundary_records[0]
        assert rec.levelno == logging.WARNING
        assert getattr(rec, "command_type", None)
        assert getattr(rec, "handler", None)

    def test_internal_validation_retries_not_logged_at_boundary(
        self, test_domain, caplog
    ):
        test_domain.register(Balance)
        test_domain.register(DebitWithInternalRetry)
        test_domain.register(DebitWithInternalRetryHandler)
        test_domain.init(traverse=False)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            test_domain.process(DebitWithInternalRetry(account_id="acc-2", amount=10))

        boundary_records = [
            r
            for r in caplog.records
            if r.name == "protean.security" and r.getMessage() == "validation_failed"
        ]
        assert len(boundary_records) == 0, (
            "validation_failed must not fire when the handler caught the error"
        )


class TestInvalidOperationAndStateLogged:
    # Protean logs these errors to ``protean.security`` only inside a handler,
    # as it does ``invariant_failed``.

    def test_invalid_operation_inside_handler_logs_security_event(
        self, test_domain, caplog
    ):
        test_domain.register(Balance)
        test_domain.register(RaiseInvalidOperation)
        test_domain.register(RaiseInvalidOperationHandler)
        test_domain.init(traverse=False)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(InvalidOperationError):
                test_domain.process(RaiseInvalidOperation(account_id="acc-1"))

        records = [
            r
            for r in caplog.records
            if r.name == "protean.security" and r.getMessage() == "invalid_operation"
        ]
        assert len(records) == 1
        assert records[0].levelno == logging.WARNING
        assert getattr(records[0], "detail", None) == "operation not allowed"

    def test_invalid_state_inside_handler_logs_security_event(
        self, test_domain, caplog
    ):
        test_domain.register(Balance)
        test_domain.register(RaiseInvalidState)
        test_domain.register(RaiseInvalidStateHandler)
        test_domain.init(traverse=False)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(InvalidStateError):
                test_domain.process(RaiseInvalidState(account_id="acc-1"))

        records = [
            r
            for r in caplog.records
            if r.name == "protean.security" and r.getMessage() == "invalid_state"
        ]
        assert len(records) == 1
        assert records[0].levelno == logging.WARNING
        assert getattr(records[0], "detail", None) == "state conflict"

    @pytest.mark.no_test_domain
    def test_invalid_operation_outside_handler_is_not_logged(self, caplog):
        # Fixtures, tests, the REPL and framework code raise these errors outside
        # a handler. Framework code, such as the ``UnitOfWork`` state checks,
        # catches them and recovers. None of them logs to ``protean.security``.
        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(InvalidOperationError):
                raise InvalidOperationError("operation not allowed")

        records = [
            r
            for r in caplog.records
            if r.name == "protean.security" and r.getMessage() == "invalid_operation"
        ]
        assert len(records) == 0

    @pytest.mark.no_test_domain
    def test_invalid_state_outside_handler_is_not_logged(self, caplog):
        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(InvalidStateError):
                raise InvalidStateError("state conflict")

        records = [
            r
            for r in caplog.records
            if r.name == "protean.security" and r.getMessage() == "invalid_state"
        ]
        assert len(records) == 0


def _security_records(caplog) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.name == "protean.security"]


class TestSyncEventHandlerLogged:
    @pytest.fixture(autouse=True)
    def sync_event_processing(self, test_domain):
        test_domain.config["event_processing"] = "sync"

    def _init_with(self, test_domain, event_handler) -> None:
        for element in (
            Balance,
            Account,
            AccountOpened,
            OpenAccount,
            OpenAccountHandler,
            event_handler,
        ):
            test_domain.register(element)
        test_domain.init(traverse=False)

    def _open_account_without_command(self, test_domain) -> None:
        with UnitOfWork():
            account = Account(account_id="acc-1")
            account.open()
            test_domain.repository_for(Account).add(account)

    def _stored_account_opened(self, test_domain):
        [message] = [
            m
            for m in test_domain.event_store.read("$all")
            if m.metadata.headers.type == AccountOpened.__type__
        ]
        return message

    def test_invariant_failure_without_a_command_is_logged_once(
        self, test_domain, caplog
    ):
        self._init_with(test_domain, OverdrawOnOpen)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(TransactionError):
                self._open_account_without_command(test_domain)

        [record] = _security_records(caplog)
        assert record.getMessage() == "invariant_failed"
        assert record.levelno == logging.WARNING
        assert record.aggregate == "Balance"

    @pytest.mark.parametrize(
        ("event_handler", "expected"),
        [
            (InvalidOperationOnOpen, "invalid_operation"),
            (InvalidStateOnOpen, "invalid_state"),
        ],
    )
    def test_invalid_operation_or_state_without_a_command_is_logged_once(
        self, test_domain, caplog, event_handler, expected
    ):
        self._init_with(test_domain, event_handler)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(TransactionError):
                self._open_account_without_command(test_domain)

        assert [r.getMessage() for r in _security_records(caplog)] == [expected]

    @pytest.mark.eventstore
    @pytest.mark.parametrize(
        ("event_handler", "expected"),
        [
            (OverdrawOnOpen, "invariant_failed"),
            (InvalidOperationOnOpen, "invalid_operation"),
        ],
    )
    def test_record_under_a_command_carries_the_ids_of_the_event(
        self, test_domain, caplog, event_handler, expected
    ):
        self._init_with(test_domain, event_handler)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(TransactionError):
                test_domain.process(OpenAccount(account_id="acc-1"), asynchronous=False)

        [record] = _security_records(caplog)
        assert record.getMessage() == expected

        event_metadata = self._stored_account_opened(test_domain).metadata.domain
        assert event_metadata.causation_id
        assert record.causation_id == event_metadata.causation_id
        assert record.correlation_id == event_metadata.correlation_id

    def _assert_failures_are_not_logged(self, caplog) -> None:
        assert "message_in_context" not in g

        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="protean.security"):
            balance = Balance(account_id="acc-2", amount=100)
            with pytest.raises(ValidationError):
                balance.amount = -1
            with pytest.raises(InvalidOperationError):
                raise InvalidOperationError("operation not allowed")

        assert _security_records(caplog) == []

    def test_failures_after_the_handler_raises_are_not_logged(
        self, test_domain, caplog
    ):
        self._init_with(test_domain, OverdrawOnOpen)

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            with pytest.raises(TransactionError):
                self._open_account_without_command(test_domain)

        # The record shows that the handler ran.
        assert [r.getMessage() for r in _security_records(caplog)] == [
            "invariant_failed"
        ]
        self._assert_failures_are_not_logged(caplog)

    def test_failures_after_the_handler_completes_are_not_logged(
        self, test_domain, caplog
    ):
        self._init_with(test_domain, CreateBalanceOnOpen)

        self._open_account_without_command(test_domain)

        # The stored balance shows that the handler ran.
        assert test_domain.repository_for(Balance).get("acc-1").amount == 100
        self._assert_failures_are_not_logged(caplog)


class TestSecurityLoggerRegistered:
    def test_framework_logger_level(self):
        from protean.utils.logging import _FRAMEWORK_LOGGERS_NORMAL

        assert _FRAMEWORK_LOGGERS_NORMAL.get("protean.security") == logging.WARNING


class TestBoundaryEmitterHappyPath:
    @pytest.mark.no_test_domain
    def test_validation_error_at_boundary_is_logged(self, caplog):
        from protean.domain.command_processor import CommandProcessor

        with caplog.at_level(logging.WARNING, logger="protean.security"):
            CommandProcessor._emit_validation_failed(
                ValidationError({"x": ["bad"]}),
                command_type="my.domain.SomeCommand",
                handler_name="SomeHandler",
            )

        boundary_records = [
            r
            for r in caplog.records
            if r.name == "protean.security" and r.getMessage() == "validation_failed"
        ]
        assert len(boundary_records) == 1
        assert (
            getattr(boundary_records[0], "command_type", None)
            == "my.domain.SomeCommand"
        )
        assert getattr(boundary_records[0], "handler", None) == "SomeHandler"
