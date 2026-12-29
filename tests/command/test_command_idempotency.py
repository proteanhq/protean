import logging
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
import redis

from protean import Aggregate, Command, CommandHandler
from protean.exceptions import DuplicateCommandError
from protean.fields import auto, field
from protean.utils.idempotency import IdempotencyStore
from protean.utils.mixins import handle
from tests.shared import REDIS_URI

REDIS_IDEMPOTENCY_URL = f"{REDIS_URI}/5"


class User(Aggregate):
    user_id: str = auto(identifier=True)
    email: str | None = None
    name: str | None = None


class Register(Command, part_of=User):
    user_id: str = field(identifier=True)
    email: str | None = None


class UserCommandHandlers(CommandHandler, part_of=User):
    @handle(Register)
    def register(self, command: Register):
        # The tests read the key from this result to show the handler can access it.
        return {
            "user_id": command.user_id,
            "idempotency_key": command._metadata.headers.idempotency_key,
        }


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(UserCommandHandlers)
    test_domain.init(traverse=False)


class TestIdempotencyKeyInHeaders:
    def test_idempotency_key_is_set_in_command_metadata_when_provided(
        self, test_domain
    ):
        identifier = str(uuid4())
        command = Register(user_id=identifier, email="john@example.com")

        test_domain.process(command, idempotency_key="key-1")

        messages = test_domain.event_store.read("test::user:command")
        assert len(messages) == 1
        assert messages[0].metadata.headers.idempotency_key == "key-1"

    def test_idempotency_key_is_none_when_not_provided(self, test_domain):
        identifier = str(uuid4())
        command = Register(user_id=identifier, email="john@example.com")

        test_domain.process(command)

        messages = test_domain.event_store.read("test::user:command")
        assert len(messages) == 1
        assert messages[0].metadata.headers.idempotency_key is None

    def test_idempotency_key_round_trips_through_event_store(self, test_domain):
        identifier = str(uuid4())
        command = Register(user_id=identifier, email="john@example.com")

        test_domain.process(command, idempotency_key="round-trip-key")

        message = test_domain.event_store.read_last_message(
            f"test::user:command-{identifier}"
        )
        assert message is not None
        assert message.metadata.headers.idempotency_key == "round-trip-key"

    def test_idempotency_key_available_in_handler(self, test_domain):
        identifier = str(uuid4())
        command = Register(user_id=identifier, email="john@example.com")

        result = test_domain.process(command, idempotency_key="handler-key")

        assert result["idempotency_key"] == "handler-key"

    def test_idempotency_key_available_in_deserialized_message(self, test_domain):
        identifier = str(uuid4())
        command = Register(user_id=identifier, email="john@example.com")

        test_domain.process(command, idempotency_key="deser-key")

        message = test_domain.event_store.read_last_message(
            f"test::user:command-{identifier}"
        )
        domain_object = message.to_domain_object()
        assert domain_object._metadata.headers.idempotency_key == "deser-key"

    def test_enrich_command_sets_idempotency_key(self, test_domain):
        identifier = str(uuid4())
        command = Register(user_id=identifier, email="john@example.com")

        enriched = test_domain._enrich_command(
            command, asynchronous=True, idempotency_key="enrich-key"
        )
        assert enriched._metadata.headers.idempotency_key == "enrich-key"

    def test_enrich_command_without_idempotency_key(self, test_domain):
        identifier = str(uuid4())
        command = Register(user_id=identifier, email="john@example.com")

        enriched = test_domain._enrich_command(command, asynchronous=True)
        assert enriched._metadata.headers.idempotency_key is None


class TestDuplicateCommandError:
    def test_duplicate_command_error_has_original_result(self):
        error = DuplicateCommandError("duplicate", original_result={"counter": 1})
        assert error.original_result == {"counter": 1}
        assert str(error) == "duplicate"

    def test_duplicate_command_error_with_none_result(self):
        error = DuplicateCommandError("duplicate")
        assert error.original_result is None


class TestNoRedisIdempotencyBehavior:
    def test_process_without_idempotency_key_always_proceeds(self, test_domain):
        id1 = str(uuid4())
        result1 = test_domain.process(Register(user_id=id1, email="a@example.com"))
        id2 = str(uuid4())
        result2 = test_domain.process(Register(user_id=id2, email="b@example.com"))

        assert result1 is not None
        assert result2 is not None

    def test_raise_on_duplicate_without_key_has_no_effect(self, test_domain):
        identifier = str(uuid4())
        result = test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            raise_on_duplicate=True,
        )
        assert result is not None

    def test_no_redis_config_bypasses_dedup(self, test_domain):
        id1 = str(uuid4())
        result1 = test_domain.process(
            Register(user_id=id1, email="a@example.com"),
            idempotency_key="key-1",
        )
        id2 = str(uuid4())
        result2 = test_domain.process(
            Register(user_id=id2, email="b@example.com"),
            idempotency_key="key-2",
        )

        assert result1 is not None
        assert result2 is not None


class TestIdempotencyStoreWithoutRedis:
    def test_is_active_is_false(self):
        store = IdempotencyStore(redis_url=None)
        assert store.is_active is False

    def test_check_returns_none(self):
        store = IdempotencyStore(redis_url=None)
        assert store.check("any-key") is None

    def test_record_success_is_noop(self):
        store = IdempotencyStore(redis_url=None)
        store.record_success("any-key", {"result": True})
        assert store.check("any-key") is None

    def test_record_handled_is_noop(self):
        store = IdempotencyStore(redis_url=None)
        store.record_handled("any-key", 3)
        assert store.check("any-key") is None

    def test_record_error_is_noop(self):
        store = IdempotencyStore(redis_url=None)
        store.record_error("any-key", "some error")
        assert store.check("any-key") is None

    def test_flush_is_noop(self):
        store = IdempotencyStore(redis_url=None)
        store.flush()

    def test_key_formatting(self):
        store = IdempotencyStore(redis_url=None)
        assert store._key("abc-123") == "idempotency:abc-123"


class TestIdempotencyStoreInvalidUrl:
    def test_invalid_url_falls_back_gracefully(self):
        store = IdempotencyStore(redis_url="redis://invalid-host:9999/0")
        assert store.is_active is False

    def test_invalid_url_check_returns_none(self):
        store = IdempotencyStore(redis_url="redis://invalid-host:9999/0")
        assert store.check("any-key") is None


class TestIdempotencyStoreWithRedis:
    pytestmark = pytest.mark.redis

    @pytest.fixture(autouse=True)
    def store(self):
        store = IdempotencyStore(redis_url=REDIS_IDEMPOTENCY_URL)
        yield store
        store.flush()

    @pytest.fixture
    def redis_client(self):
        client = redis.Redis.from_url(REDIS_IDEMPOTENCY_URL)
        yield client
        client.close()

    def test_is_active_when_connected(self, store):
        assert store.is_active is True

    def test_check_returns_none_on_cache_miss(self, store):
        assert store.check("nonexistent-key") is None

    def test_record_success_and_check(self, store):
        store.record_success("key-1", {"counter": 1})
        result = store.check("key-1")
        assert result == {"status": "success", "result": {"counter": 1}}

    def test_record_success_with_custom_ttl(self, store):
        store.record_success("key-ttl", "result", ttl=120)
        result = store.check("key-ttl")
        assert result == {"status": "success", "result": "result"}

    def test_record_accepted_and_check(self, store):
        store.record_accepted("key-acc", 7)
        result = store.check("key-acc")
        assert result == {"status": "accepted", "result": 7}

    def test_record_accepted_keeps_a_success_and_takes_its_result(self, store):
        store.record_success("key-done", 12)
        store.record_accepted("key-done", None)
        assert store.check("key-done") == {"status": "success", "result": None}

    def test_record_accepted_replaces_an_error(self, store, redis_client):
        store.record_error("key-retry", "handler_failed")
        store.record_accepted("key-retry", 3, ttl=120)
        assert store.check("key-retry") == {"status": "accepted", "result": 3}
        assert 0 < redis_client.ttl("idempotency:key-retry") <= 120

    def test_record_handled_keeps_the_result_of_an_accepted_entry(self, store):
        store.record_accepted("key-handled", None)
        store.record_handled("key-handled", 9)
        assert store.check("key-handled") == {"status": "success", "result": None}

    def test_record_handled_keeps_a_success(self, store):
        store.record_success("key-handled-done", "original")
        store.record_handled("key-handled-done", 9)
        assert store.check("key-handled-done") == {
            "status": "success",
            "result": "original",
        }

    def test_record_handled_without_an_entry_records_the_result(
        self, store, redis_client
    ):
        store.record_handled("key-handled-new", 9, ttl=120)
        assert store.check("key-handled-new") == {"status": "success", "result": 9}
        assert 0 < redis_client.ttl("idempotency:key-handled-new") <= 120

    def test_record_error_and_check(self, store):
        store.record_error("key-err", "handler_failed")
        result = store.check("key-err")
        assert result == {"status": "error", "error": "handler_failed"}

    def test_record_error_with_custom_ttl(self, store):
        store.record_error("key-err-ttl", "handler_failed", ttl=5)
        result = store.check("key-err-ttl")
        assert result == {"status": "error", "error": "handler_failed"}

    def test_flush_clears_entries(self, store):
        store.record_success("key-flush", "data")
        assert store.check("key-flush") is not None

        store.flush()
        assert store.check("key-flush") is None

    def test_flush_preserves_unrelated_keys(self, store, redis_client):
        unrelated_entries = {
            "session:abc": b"user-1",
            "idempotency": b"prefix-only",
            "idempotencyX": b"missing-colon",
            "xidempotency:1": b"prefixed-namespace",
        }
        redis_client.mset(unrelated_entries)
        try:
            store.record_success("cmd-1", {"ok": True})
            assert redis_client.exists("idempotency:cmd-1") == 1

            store.flush()

            assert redis_client.exists("idempotency:cmd-1") == 0
            assert redis_client.mget(unrelated_entries.keys()) == list(
                unrelated_entries.values()
            )
        finally:
            redis_client.delete(*unrelated_entries)

    def test_flush_clears_entries_across_batches(self, store, redis_client):
        entry_count = store._DELETE_BATCH_SIZE + 3
        for index in range(entry_count):
            key = f"batch-{index}"
            if index % 2:
                store.record_success(key, {"index": index})
            else:
                store.record_error(key, "handler_failed")

        keys = list(redis_client.scan_iter(match="idempotency:batch-*"))
        assert len(keys) == entry_count

        store.flush()

        assert list(redis_client.scan_iter(match="idempotency:batch-*")) == []

    def test_flush_with_no_entries(self, store, caplog):
        store.flush()
        caplog.clear()
        caplog.set_level(logging.WARNING, logger="protean.utils.idempotency")

        store.flush()

        assert caplog.records == []

    def test_flush_with_exact_batch_does_not_warn(self, store, redis_client, caplog):
        entry_count = store._DELETE_BATCH_SIZE
        for index in range(entry_count):
            store.record_success(f"exact-batch-{index}", {"index": index})

        keys = list(redis_client.scan_iter(match="idempotency:exact-batch-*"))
        assert len(keys) == entry_count
        caplog.set_level(logging.WARNING, logger="protean.utils.idempotency")
        caplog.clear()

        store.flush()

        assert caplog.records == []
        assert list(redis_client.scan_iter(match="idempotency:exact-batch-*")) == []


class TestIdempotencyStoreErrorHandling:
    """Inject Redis failures through a mock client.

    A live Redis server cannot reliably fail on demand, so these error paths need
    the mock.
    """

    def _make_store_with_mock(self) -> tuple[IdempotencyStore, MagicMock]:
        store = IdempotencyStore(redis_url=None)
        mock_redis = MagicMock()
        store._redis = mock_redis
        return store, mock_redis

    def test_check_returns_none_on_redis_error(self):
        store, mock_redis = self._make_store_with_mock()
        mock_redis.get.side_effect = ConnectionError("Redis down")

        assert store.check("key-1") is None

    def test_record_success_handles_redis_error(self):
        store, mock_redis = self._make_store_with_mock()
        mock_redis.setex.side_effect = ConnectionError("Redis down")

        store.record_success("key-1", "result")

    def test_record_handled_handles_redis_error(self, caplog):
        store, mock_redis = self._make_store_with_mock()
        mock_redis.transaction.side_effect = ConnectionError("Redis down")
        caplog.set_level(logging.WARNING, logger="protean.utils.idempotency")

        store.record_handled("key-1", 3)

        assert caplog.messages == ["Failed to record idempotency success for key key-1"]

    def test_record_error_handles_redis_error(self):
        store, mock_redis = self._make_store_with_mock()
        mock_redis.setex.side_effect = ConnectionError("Redis down")

        store.record_error("key-1", "handler_failed")

    def test_flush_handles_redis_error(self, caplog):
        store, mock_redis = self._make_store_with_mock()
        mock_redis.scan_iter.side_effect = ConnectionError("Redis down")
        caplog.set_level(logging.WARNING, logger="protean.utils.idempotency")

        store.flush()

        mock_redis.flushdb.assert_not_called()
        assert caplog.messages == ["Failed to flush idempotency store"]

    def test_flush_logs_delete_error_after_full_batch(self, caplog):
        store, mock_redis = self._make_store_with_mock()
        mock_redis.scan_iter.return_value = iter(
            f"idempotency:key-{index}" for index in range(501)
        )
        mock_redis.delete.side_effect = [None, ConnectionError("Redis down")]
        caplog.set_level(logging.WARNING, logger="protean.utils.idempotency")

        store.flush()

        assert mock_redis.delete.call_count == 2
        mock_redis.flushdb.assert_not_called()
        assert caplog.messages == ["Failed to flush idempotency store"]
