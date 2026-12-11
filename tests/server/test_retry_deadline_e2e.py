"""A retry stopped by the command deadline takes the same error path as an exhausted retry.

The retry loop re-raises when the next attempt would start past the deadline.
The event store subscription records an idempotent success only when
``handle_message`` returns True. A False result keeps the command eligible for
redelivery.
"""

import time
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.fields import Identifier, String
from protean.server import Engine
from protean.utils.eventing import Message
from protean.utils.mixins import handle

attempts = 0
errors_handled = 0


class Order(BaseAggregate):
    id = Identifier(identifier=True)
    note = String()


class Submit(BaseCommand):
    order_id = Identifier()


class FlakyHandler(BaseCommandHandler):
    @handle(Submit)
    def submit(self, command: Submit) -> None:
        global attempts
        attempts += 1
        raise ConnectionError("transient down")

    @classmethod
    def handle_error(cls, exc, message) -> None:
        global errors_handled
        errors_handled += 1


@pytest.fixture(autouse=True)
def elements(test_domain):
    test_domain.register(Order, event_sourced=True)
    test_domain.register(Submit, part_of=Order)
    # Retries are on, and the 3600-second backoff below puts any retry past a
    # near-future deadline.
    test_domain.register(FlakyHandler, part_of=Order, retries=3, backoff="fixed")
    test_domain.init(traverse=False)
    test_domain.config["server"]["transient_retry"]["base_delay_seconds"] = 3600


@pytest.fixture(autouse=True)
def reset():
    global attempts, errors_handled
    attempts = 0
    errors_handled = 0
    yield


@pytest.fixture(autouse=True)
def no_retry_sleep(monkeypatch):
    """Make a backoff sleep in the retry loop raise.

    A regression in the deadline guard would make the retry loop sleep for the
    3600-second backoff and hang the suite for an hour. The proxy replaces
    ``sleep`` only on the ``time`` module in ``protean.utils.mixins``. A
    ``time.sleep`` elsewhere in the engine still runs.
    """

    def _fail(seconds: float) -> None:
        raise AssertionError(
            f"retry attempted a {seconds}s backoff sleep; the deadline guard "
            "should have stopped the loop before sleeping"
        )

    class _TimeProxy:
        sleep = staticmethod(_fail)

        def __getattr__(self, name):
            return getattr(time, name)

    monkeypatch.setattr("protean.utils.mixins.time", _TimeProxy())


def _message_with_deadline(test_domain, deadline):
    command = Submit(order_id=str(uuid4()))
    enriched = test_domain._command_processor.enrich(
        command, asynchronous=True, deadline=deadline
    )
    return Message.from_domain_object(enriched)


@pytest.mark.asyncio
async def test_deadline_stopped_retry_routes_through_error_path(test_domain):
    # The first attempt starts before this deadline, and any retry would start
    # after it.
    near = datetime.now(UTC) + timedelta(seconds=2)
    message = _message_with_deadline(test_domain, near)

    engine = Engine(domain=test_domain, test_mode=True)
    result = await engine.handle_message(FlakyHandler, message)

    assert attempts == 1
    assert errors_handled == 1
    assert result is False
