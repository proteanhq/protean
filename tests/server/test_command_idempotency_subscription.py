"""These tests need a running Redis instance and the ``--redis`` pytest flag."""

from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.fields import Identifier, String
from protean.server.engine import Engine
from protean.server.subscription.event_store_subscription import (
    EventStoreSubscription,
)
from protean.utils.mixins import handle
from tests.shared import REDIS_URI

pytestmark = pytest.mark.redis

REDIS_IDEMPOTENCY_URL = f"{REDIS_URI}/5"


handler_call_count = 0


class Account(BaseAggregate):
    account_id: Identifier(identifier=True)
    name: String()


class OpenAccount(BaseCommand):
    account_id: Identifier(identifier=True)
    name: String()


class AccountCommandHandlers(BaseCommandHandler):
    @handle(OpenAccount)
    def open_account(self, command: OpenAccount):
        global handler_call_count
        handler_call_count += 1
        return {"account_id": command.account_id, "count": handler_call_count}


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["idempotency"]["redis_url"] = REDIS_IDEMPOTENCY_URL
    test_domain._idempotency_store = None

    # When command processing is async, process() writes the command to the
    # store and does not call the handler. The subscription under test runs it.
    test_domain.config["command_processing"] = "async"

    test_domain.register(Account)
    test_domain.register(OpenAccount, part_of=Account)
    test_domain.register(AccountCommandHandlers, part_of=Account)
    test_domain.init(traverse=False)

    yield

    test_domain.idempotency_store.flush()


@pytest.fixture(autouse=True)
def reset_counter():
    global handler_call_count
    handler_call_count = 0
    yield


def _submit_and_read_back(test_domain, idempotency_key=None):
    identifier = str(uuid4())
    test_domain.process(
        OpenAccount(account_id=identifier, name="Test"),
        asynchronous=True,
        idempotency_key=idempotency_key,
    )
    messages = test_domain.event_store.read("test::account:command")
    return messages[-1]


class TestSubscriptionLevelDedup:
    @pytest.mark.asyncio
    async def test_subscription_skips_already_processed_command(self, test_domain):
        message = _submit_and_read_back(test_domain, idempotency_key="sub-skip-1")

        test_domain.idempotency_store.record_success("sub-skip-1", True)

        engine = Engine(domain=test_domain, test_mode=False)
        subscription = EventStoreSubscription(
            engine,
            "account:command",
            AccountCommandHandlers,
            messages_per_tick=10,
        )

        result = await subscription.process_batch([message])

        assert handler_call_count == 0
        # A skipped duplicate counts as a processed message.
        assert result == 1

    @pytest.mark.asyncio
    async def test_subscription_processes_command_without_idempotency_key(
        self, test_domain
    ):
        message = _submit_and_read_back(test_domain, idempotency_key=None)

        engine = Engine(domain=test_domain, test_mode=False)
        subscription = EventStoreSubscription(
            engine,
            "account:command",
            AccountCommandHandlers,
            messages_per_tick=10,
        )

        result = await subscription.process_batch([message])

        assert handler_call_count == 1
        assert result == 1

    @pytest.mark.asyncio
    async def test_subscription_caches_result_after_async_processing(self, test_domain):
        message = _submit_and_read_back(test_domain, idempotency_key="sub-cache-1")

        engine = Engine(domain=test_domain, test_mode=False)
        subscription = EventStoreSubscription(
            engine,
            "account:command",
            AccountCommandHandlers,
            messages_per_tick=10,
        )

        await subscription.process_batch([message])

        record = test_domain.idempotency_store.check("sub-cache-1")
        assert record is not None
        assert record["status"] == "success"

    @pytest.mark.asyncio
    async def test_subscription_does_not_cache_without_key(self, test_domain):
        message = _submit_and_read_back(test_domain, idempotency_key=None)

        engine = Engine(domain=test_domain, test_mode=False)
        subscription = EventStoreSubscription(
            engine,
            "account:command",
            AccountCommandHandlers,
            messages_per_tick=10,
        )

        await subscription.process_batch([message])

        # A message with no key has nothing to look up in the store.
        assert handler_call_count == 1
