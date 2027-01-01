"""The exceptions that leave a Unit of Work when a synchronous subscriber raises."""

import pytest

from protean import Aggregate, Command, CommandHandler, Subscriber
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import (
    ConfigurationError,
    ExpectedVersionError,
    TransactionError,
)
from protean.fields import field
from protean.utils.mixins import handle

STREAM = "payments"


class Order(Aggregate):
    order_id: str = field(identifier=True, max_length=50)


class ShipOrder(Command, part_of=Order):
    order_id: str = field(identifier=True, max_length=50)


class ShipOrderHandler(CommandHandler, part_of=Order):
    @handle(ShipOrder)
    def ship(self, command: ShipOrder) -> None:
        raise ValueError("no stock")


class FailingSubscriber(Subscriber, stream=STREAM):
    error: Exception

    def __call__(self, payload: dict) -> None:
        raise type(self).error


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["message_processing"] = "sync"
    test_domain.config["command_processing"] = "sync"
    test_domain.register(Order)
    test_domain.register(ShipOrder)
    test_domain.register(ShipOrderHandler)
    test_domain.register(FailingSubscriber)
    test_domain.init(traverse=False)


UNCHANGED = [
    TransactionError("payment rolled back"),
    ExpectedVersionError("stale order"),
    ConfigurationError("no gateway"),
]


@pytest.mark.parametrize("error", UNCHANGED, ids=lambda e: type(e).__name__)
def test_these_exceptions_leave_the_commit_unchanged(test_domain, error):
    FailingSubscriber.error = error

    with pytest.raises(type(error)) as exc_info:
        with UnitOfWork():
            test_domain.brokers["default"].publish(STREAM, {"id": "1"})

    assert exc_info.value is error


def test_any_other_exception_is_the_cause_of_a_transaction_error(test_domain):
    error = ValueError("card declined")
    FailingSubscriber.error = error

    with pytest.raises(TransactionError) as exc_info:
        with UnitOfWork():
            test_domain.brokers["default"].publish(STREAM, {"id": "1"})

    assert exc_info.value.__cause__ is error


@pytest.mark.parametrize("error", UNCHANGED, ids=lambda e: type(e).__name__)
def test_a_failed_deferred_command_groups_both_failures(test_domain, error):
    FailingSubscriber.error = error

    with pytest.raises(TransactionError) as exc_info:
        with UnitOfWork():
            test_domain.process(ShipOrder(order_id="1"), asynchronous=True)
            test_domain.brokers["default"].publish(STREAM, {"id": "1"})

    cause = exc_info.value.__cause__
    assert isinstance(cause, ExceptionGroup)
    subscriber_failure, command_failure = cause.exceptions
    assert subscriber_failure is error
    assert str(command_failure) == "no stock"
