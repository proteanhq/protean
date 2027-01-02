"""These tests need a running Redis instance and the ``--redis`` pytest flag."""

from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler
from protean.exceptions import DuplicateCommandError
from protean.fields import auto, field
from protean.server.engine import Engine
from protean.server.subscription.event_store_subscription import (
    EventStoreSubscription,
    ReplayOutcome,
)
from protean.utils.idempotency import IdempotencyStore
from protean.utils.mixins import handle
from tests.shared import REDIS_URI

pytestmark = pytest.mark.redis

REDIS_IDEMPOTENCY_URL = f"{REDIS_URI}/5"


handler_call_count = 0
fail_next_call = False


class Account(Aggregate):
    account_id: str = auto(identifier=True)
    name: str | None = None


class OpenAccount(Command, part_of=Account):
    account_id: str = field(identifier=True)
    name: str | None = None


class AccountCommandHandlers(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def open_account(self, command: OpenAccount):
        global handler_call_count, fail_next_call
        handler_call_count += 1
        if fail_next_call:
            fail_next_call = False
            raise RuntimeError("transient failure")
        return {"account_id": command.account_id, "count": handler_call_count}


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["idempotency"]["redis_url"] = REDIS_IDEMPOTENCY_URL
    test_domain._idempotency_store = None

    # When command processing is async, process() writes the command to the
    # store and does not call the handler. The subscription under test runs it.
    test_domain.config["command_processing"] = "async"

    test_domain.register(Account)
    test_domain.register(OpenAccount)
    test_domain.register(AccountCommandHandlers)
    test_domain.init(traverse=False)

    yield

    test_domain.idempotency_store.flush()


@pytest.fixture(autouse=True)
def reset_counter():
    global handler_call_count, fail_next_call
    handler_call_count = 0
    fail_next_call = False
    yield


def _subscription(test_domain, max_retries: int = 3) -> EventStoreSubscription:
    return EventStoreSubscription(
        Engine(domain=test_domain, test_mode=False),
        "account:command",
        AccountCommandHandlers,
        messages_per_tick=10,
        max_retries=max_retries,
        recovery_interval_seconds=0,
        retry_delay_seconds=0,
    )


def _submit_and_read_back(test_domain, idempotency_key=None):
    identifier = str(uuid4())
    test_domain.process(
        OpenAccount(account_id=identifier, name="Test"),
        asynchronous=True,
        idempotency_key=idempotency_key,
    )
    messages = test_domain.event_store.read("test::account:command")
    return messages[-1]


class TestAsyncSubmission:
    def test_records_the_key_as_accepted(self, test_domain):
        position = test_domain.process(
            OpenAccount(account_id=str(uuid4()), name="Test"),
            asynchronous=True,
            idempotency_key="accepted-1",
        )

        assert handler_call_count == 0
        assert test_domain.idempotency_store.check("accepted-1") == {
            "status": "accepted",
            "result": position,
        }

    def test_repeat_raises_when_asked(self, test_domain):
        command = OpenAccount(account_id=str(uuid4()), name="Test")
        position = test_domain.process(
            command, asynchronous=True, idempotency_key="accepted-raise-1"
        )

        with pytest.raises(DuplicateCommandError) as exc_info:
            test_domain.process(
                command,
                asynchronous=True,
                idempotency_key="accepted-raise-1",
                raise_on_duplicate=True,
            )

        assert exc_info.value.original_result == position
        assert len(test_domain.event_store.read("test::account:command")) == 1


class TestSubscriptionLevelDedup:
    @pytest.mark.asyncio
    async def test_subscription_skips_already_processed_command(self, test_domain):
        message = _submit_and_read_back(test_domain, idempotency_key="sub-skip-1")

        test_domain.idempotency_store.record_success("sub-skip-1", True)

        subscription = _subscription(test_domain)

        result = await subscription.process_batch([message])

        assert handler_call_count == 0
        # A skipped duplicate counts as a processed message.
        assert result == 1

    @pytest.mark.asyncio
    async def test_subscription_processes_command_without_idempotency_key(
        self, test_domain
    ):
        message = _submit_and_read_back(test_domain, idempotency_key=None)

        subscription = _subscription(test_domain)

        result = await subscription.process_batch([message])

        assert handler_call_count == 1
        assert result == 1

    @pytest.mark.asyncio
    async def test_subscription_caches_result_after_async_processing(self, test_domain):
        message = _submit_and_read_back(test_domain, idempotency_key="sub-cache-1")

        subscription = _subscription(test_domain)

        await subscription.process_batch([message])

        assert handler_call_count == 1
        record = test_domain.idempotency_store.check("sub-cache-1")
        assert record is not None
        assert record["status"] == "success"

    @pytest.mark.asyncio
    async def test_repeat_submission_with_the_same_key_runs_the_handler_once(
        self, test_domain
    ):
        identifier = str(uuid4())
        command = OpenAccount(account_id=identifier, name="Test")
        first = test_domain.process(
            command, asynchronous=True, idempotency_key="sub-repeat-1"
        )
        message = test_domain.event_store.read("test::account:command")[-1]

        subscription = _subscription(test_domain)
        await subscription.process_batch([message])

        second = test_domain.process(
            command, asynchronous=True, idempotency_key="sub-repeat-1"
        )
        # A redelivery of the stored command is skipped
        await subscription.process_batch([message])

        assert handler_call_count == 1
        assert second == first
        assert len(test_domain.event_store.read("test::account:command")) == 1
        assert test_domain.idempotency_store.check("sub-repeat-1") == {
            "status": "success",
            "result": first,
        }

    @pytest.mark.asyncio
    async def test_success_keeps_the_result_of_the_accepted_entry(self, test_domain):
        message = _submit_and_read_back(test_domain, idempotency_key="sub-keep-1")
        test_domain.idempotency_store.record_accepted("sub-keep-1", None)

        await _subscription(test_domain).process_batch([message])

        assert handler_call_count == 1
        assert test_domain.idempotency_store.check("sub-keep-1") == {
            "status": "success",
            "result": None,
        }

    @pytest.mark.asyncio
    async def test_success_without_an_accepted_entry_records_the_stream_position(
        self, test_domain
    ):
        message = _submit_and_read_back(test_domain, idempotency_key="sub-lost-1")
        test_domain.idempotency_store.flush()

        await _subscription(test_domain).process_batch([message])

        assert handler_call_count == 1
        assert test_domain.idempotency_store.check("sub-lost-1") == {
            "status": "success",
            "result": message.metadata.event_store.position,
        }

    @pytest.mark.asyncio
    async def test_accepted_entry_written_while_the_worker_records_keeps_its_result(
        self, test_domain, monkeypatch
    ):
        message = _submit_and_read_back(test_domain, idempotency_key="sub-race-1")
        store = test_domain.idempotency_store
        store.flush()
        submitter = IdempotencyStore(redis_url=REDIS_IDEMPOTENCY_URL)
        real_transaction = store._redis.transaction
        raced = False

        # The submission records ``accepted`` after the worker reads the key
        # and before the worker writes ``success``
        def transaction_with_a_racing_submission(func, *watches, **kwargs):
            def func_with_race(pipe):
                real_get = pipe.get

                def get_then_accept(name):
                    nonlocal raced
                    value = real_get(name)
                    if not raced:
                        raced = True
                        submitter.record_accepted("sub-race-1", None)
                    return value

                pipe.get = get_then_accept
                return func(pipe)

            return real_transaction(func_with_race, *watches, **kwargs)

        monkeypatch.setattr(
            store._redis, "transaction", transaction_with_a_racing_submission
        )

        await _subscription(test_domain).process_batch([message])

        assert raced
        assert handler_call_count == 1
        assert store.check("sub-race-1") == {"status": "success", "result": None}

    @pytest.mark.asyncio
    async def test_recovered_command_records_the_key_as_success(self, test_domain):
        global fail_next_call
        message = _submit_and_read_back(test_domain, idempotency_key="sub-recover-1")
        subscription = _subscription(test_domain)

        fail_next_call = True
        await subscription.process_batch([message])
        record = test_domain.idempotency_store.check("sub-recover-1")
        assert record["status"] == "accepted"

        recovered = await subscription.run_recovery_pass()

        assert recovered == 1
        assert handler_call_count == 2
        record = test_domain.idempotency_store.check("sub-recover-1")
        assert record["status"] == "success"

    @pytest.mark.asyncio
    async def test_replayed_command_records_the_key_as_success(self, test_domain):
        global fail_next_call
        position = test_domain.process(
            OpenAccount(account_id=str(uuid4()), name="Test"),
            asynchronous=True,
            idempotency_key="sub-replay-1",
        )
        message = test_domain.event_store.read("test::account:command")[-1]
        subscription = _subscription(test_domain, max_retries=1)

        # Fail the first run and its one retry. The second recovery pass finds no
        # retry left and exhausts the position.
        fail_next_call = True
        await subscription.process_batch([message])
        fail_next_call = True
        await subscription.run_recovery_pass()
        await subscription.run_recovery_pass()
        assert handler_call_count == 2
        assert subscription._failed_positions == {}
        assert test_domain.idempotency_store.check("sub-replay-1") == {
            "status": "accepted",
            "result": position,
        }

        outcome = await subscription.replay_exhausted(
            message,
            message.metadata.event_store.global_position,
            message_type=message.metadata.headers.type,
            message_id=message.metadata.headers.id,
            stream_name=message.metadata.headers.stream,
            stream_position=message.metadata.event_store.position,
            retry_count=1,
        )

        assert outcome is ReplayOutcome.RESOLVED
        assert handler_call_count == 3
        assert test_domain.idempotency_store.check("sub-replay-1") == {
            "status": "success",
            "result": position,
        }

        await _subscription(test_domain).process_batch([message])
        assert handler_call_count == 3

    @pytest.mark.asyncio
    async def test_accepted_entry_written_after_the_worker_keeps_the_submission_result(
        self, test_domain
    ):
        command = OpenAccount(account_id=str(uuid4()), name="Test")
        test_domain.process(command, asynchronous=True, idempotency_key="sub-late-1")
        message = test_domain.event_store.read("test::account:command")[-1]
        test_domain.idempotency_store.flush()

        # The worker handles the command before the submission records its key
        await _subscription(test_domain).process_batch([message])
        test_domain.idempotency_store.record_accepted("sub-late-1", None)

        repeat = test_domain.process(
            command, asynchronous=True, idempotency_key="sub-late-1"
        )

        assert repeat is None
        assert test_domain.idempotency_store.check("sub-late-1") == {
            "status": "success",
            "result": None,
        }

    @pytest.mark.asyncio
    async def test_recovery_keeps_an_existing_success_entry(self, test_domain):
        global fail_next_call
        message = _submit_and_read_back(test_domain, idempotency_key="sub-rerun-1")
        subscription = _subscription(test_domain)

        fail_next_call = True
        await subscription.process_batch([message])
        # A prior recovery recorded success, then failed to write its resolution
        test_domain.idempotency_store.record_success("sub-rerun-1", "original")

        await subscription.run_recovery_pass()

        assert test_domain.idempotency_store.check("sub-rerun-1") == {
            "status": "success",
            "result": "original",
        }

    @pytest.mark.asyncio
    async def test_subscription_does_not_cache_without_key(self, test_domain):
        message = _submit_and_read_back(test_domain, idempotency_key=None)

        subscription = _subscription(test_domain)

        await subscription.process_batch([message])

        # A message with no key has nothing to look up in the store.
        assert handler_call_count == 1
