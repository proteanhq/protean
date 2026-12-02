"""Command idempotency against a real Redis.

These tests need a running Redis and the ``--redis`` pytest flag.
"""

import time
from uuid import uuid4

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.exceptions import DuplicateCommandError
from protean.fields import Identifier, String
from protean.utils.mixins import handle
from tests.shared import REDIS_URI

# The store's flush empties its whole Redis database, so these tests use their own.
REDIS_IDEMPOTENCY_URL = f"{REDIS_URI}/5"

pytestmark = pytest.mark.redis


call_counter = 0


class User(BaseAggregate):
    user_id: Identifier(identifier=True)
    email: String()
    name: String()


class Register(BaseCommand):
    user_id: Identifier(identifier=True)
    email: String()


class UserCommandHandlers(BaseCommandHandler):
    @handle(Register)
    def register(self, command: Register):
        global call_counter
        call_counter += 1
        return {"user_id": command.user_id, "counter": call_counter}


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["idempotency"]["redis_url"] = REDIS_IDEMPOTENCY_URL
    # Reset the lazily-initialized store so it reads the new config.
    test_domain._idempotency_store = None

    test_domain.register(User)
    test_domain.register(Register, part_of=User)
    test_domain.register(UserCommandHandlers, part_of=User)
    test_domain.init(traverse=False)

    yield

    test_domain.idempotency_store.flush()


@pytest.fixture(autouse=True)
def reset_counter():
    global call_counter
    call_counter = 0
    yield


class TestSyncDuplication:
    def test_sync_duplicate_returns_cached_result(self, test_domain):
        identifier = str(uuid4())

        result1 = test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            idempotency_key="sync-dup-1",
        )
        result2 = test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            idempotency_key="sync-dup-1",
        )

        assert result1 == result2
        assert call_counter == 1

    def test_different_keys_are_processed_independently(self, test_domain):
        test_domain.process(
            Register(user_id=str(uuid4()), email="a@example.com"),
            idempotency_key="key-A",
        )
        test_domain.process(
            Register(user_id=str(uuid4()), email="b@example.com"),
            idempotency_key="key-B",
        )

        assert call_counter == 2

    def test_raise_on_duplicate_raises_exception(self, test_domain):
        identifier = str(uuid4())
        original_result = test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            idempotency_key="raise-key-1",
        )

        with pytest.raises(DuplicateCommandError) as exc_info:
            test_domain.process(
                Register(user_id=identifier, email="a@example.com"),
                idempotency_key="raise-key-1",
                raise_on_duplicate=True,
            )

        assert exc_info.value.original_result == original_result

    def test_raise_on_duplicate_on_first_call_does_not_raise(self, test_domain):
        identifier = str(uuid4())
        result = test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            idempotency_key="fresh-raise-key",
            raise_on_duplicate=True,
        )
        assert result is not None


class TestAsyncDuplication:
    def test_async_duplicate_returns_cached_position(self, test_domain):
        identifier = str(uuid4())

        position1 = test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            asynchronous=True,
            idempotency_key="async-dup-1",
        )
        position2 = test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            asynchronous=True,
            idempotency_key="async-dup-1",
        )

        assert position1 == position2
        messages = test_domain.event_store.read("test::user:command")
        assert len(messages) == 1


class TestFailureRecovery:
    def test_failed_sync_processing_allows_retry(self, test_domain):
        test_domain.config["idempotency"]["error_ttl"] = 1
        test_domain._idempotency_store = None

        # A second handler for Register would fail with the multiple-handlers error.
        class Activate(BaseCommand):
            user_id: Identifier(identifier=True)

        fail_once = {"should_fail": True}

        class ActivateHandlers(BaseCommandHandler):
            @handle(Activate)
            def activate(self, command: Activate):
                if fail_once["should_fail"]:
                    fail_once["should_fail"] = False
                    raise RuntimeError("Transient error")
                return {"user_id": command.user_id, "status": "success"}

        test_domain.register(Activate, part_of=User)
        test_domain.register(ActivateHandlers, part_of=User)
        test_domain.init(traverse=False)

        identifier = str(uuid4())

        with pytest.raises(RuntimeError, match="Transient error"):
            test_domain.process(
                Activate(user_id=identifier),
                idempotency_key="fail-retry-key",
            )

        # Sleep past the 1-second error TTL so the retry runs the handler.
        time.sleep(1.5)

        result = test_domain.process(
            Activate(user_id=identifier),
            idempotency_key="fail-retry-key",
        )
        assert result["status"] == "success"


class TestTTLExpiry:
    def test_idempotency_store_ttl_expiry(self, test_domain):
        test_domain.config["idempotency"]["ttl"] = 1
        test_domain._idempotency_store = None

        identifier = str(uuid4())

        test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            idempotency_key="ttl-key",
        )
        assert call_counter == 1

        # Sleep past the 1-second TTL.
        time.sleep(1.5)

        test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            idempotency_key="ttl-key",
        )
        assert call_counter == 2


class TestFullFlowIntegration:
    """Run the flows in "How the Layers Work Together" of ``docs/patterns/command-idempotency.md``."""

    def test_full_flow_sync_with_retry(self, test_domain):
        identifier = str(uuid4())

        result1 = test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            idempotency_key="full-sync-1",
        )
        assert call_counter == 1
        assert result1["user_id"] == identifier

        result2 = test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            idempotency_key="full-sync-1",
        )

        assert result1 == result2
        assert call_counter == 1

        messages = test_domain.event_store.read("test::user:command")
        assert len(messages) == 1

    def test_full_flow_failed_then_retry(self, test_domain):
        test_domain.config["idempotency"]["error_ttl"] = 1
        test_domain._idempotency_store = None

        class UpdateEmail(BaseCommand):
            user_id: Identifier(identifier=True)
            email: String()

        fail_flag = {"should_fail": True}

        class UpdateEmailHandlers(BaseCommandHandler):
            @handle(UpdateEmail)
            def update_email(self, command: UpdateEmail):
                if fail_flag["should_fail"]:
                    fail_flag["should_fail"] = False
                    raise RuntimeError("DB connection lost")
                return {"email": command.email, "status": "updated"}

        test_domain.register(UpdateEmail, part_of=User)
        test_domain.register(UpdateEmailHandlers, part_of=User)
        test_domain.init(traverse=False)

        identifier = str(uuid4())

        with pytest.raises(RuntimeError, match="DB connection lost"):
            test_domain.process(
                UpdateEmail(user_id=identifier, email="new@example.com"),
                idempotency_key="fail-flow-1",
            )

        # Sleep past the 1-second error TTL.
        time.sleep(1.5)

        result = test_domain.process(
            UpdateEmail(user_id=identifier, email="new@example.com"),
            idempotency_key="fail-flow-1",
        )
        assert result["status"] == "updated"

        result2 = test_domain.process(
            UpdateEmail(user_id=identifier, email="new@example.com"),
            idempotency_key="fail-flow-1",
        )
        assert result == result2

    def test_idempotency_key_passed_to_external_service(self, test_domain):
        class ChargePayment(BaseCommand):
            user_id: Identifier(identifier=True)
            amount: String()

        class ChargePaymentHandlers(BaseCommandHandler):
            @handle(ChargePayment)
            def charge(self, command: ChargePayment):
                key = command._metadata.headers.idempotency_key
                return {"amount": command.amount, "external_key": key}

        test_domain.register(ChargePayment, part_of=User)
        test_domain.register(ChargePaymentHandlers, part_of=User)
        test_domain.init(traverse=False)

        identifier = str(uuid4())
        result = test_domain.process(
            ChargePayment(user_id=identifier, amount="99.99"),
            idempotency_key="stripe-key-abc123",
        )

        assert result["external_key"] == "stripe-key-abc123"
        assert result["amount"] == "99.99"
