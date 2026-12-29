"""Command idempotency against a real Redis.

These tests need a running Redis and the ``--redis`` pytest flag.
"""

import logging
from uuid import uuid4

import pytest

from protean import Aggregate, Command, CommandHandler, Domain, Event, UnitOfWork
from protean.core import unit_of_work
from protean.core.aggregate import apply
from protean.exceptions import DuplicateCommandError, TransactionError
from protean.fields import auto, field
from protean.utils.idempotency import ACCEPTED
from protean.utils.mixins import handle
from tests.shared import REDIS_URI

REDIS_IDEMPOTENCY_URL = f"{REDIS_URI}/5"

pytestmark = pytest.mark.redis


call_counter = 0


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
        global call_counter
        call_counter += 1
        return {"user_id": command.user_id, "counter": call_counter}


# A second handler for Register would fail with the multiple-handlers error.
class Activate(Command, part_of=User):
    user_id: str = field(identifier=True)


activate_fail_once = {"should_fail": True}


class ActivateHandlers(CommandHandler, part_of=User):
    @handle(Activate)
    def activate(self, command: Activate):
        if activate_fail_once["should_fail"]:
            activate_fail_once["should_fail"] = False
            raise RuntimeError("Transient error")
        return {"user_id": command.user_id, "status": "success"}


class UpdateEmail(Command, part_of=User):
    user_id: str = field(identifier=True)
    email: str | None = None


update_email_fail_flag = {"should_fail": True}


class UpdateEmailHandlers(CommandHandler, part_of=User):
    @handle(UpdateEmail)
    def update_email(self, command: UpdateEmail):
        if update_email_fail_flag["should_fail"]:
            update_email_fail_flag["should_fail"] = False
            raise RuntimeError("DB connection lost")
        return {"email": command.email, "status": "updated"}


class ChargePayment(Command, part_of=User):
    user_id: str = field(identifier=True)
    amount: str | None = None


class ChargePaymentHandlers(CommandHandler, part_of=User):
    @handle(ChargePayment)
    def charge(self, command: ChargePayment):
        key = command._metadata.headers.idempotency_key
        return {"amount": command.amount, "external_key": key}


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.config["idempotency"]["redis_url"] = REDIS_IDEMPOTENCY_URL
    # Reset the lazily-initialized store so it reads the new config.
    test_domain._idempotency_store = None

    test_domain.register(User)
    test_domain.register(Register)
    test_domain.register(UserCommandHandlers)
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


TTL_SECONDS = 30


def _expire(domain, idempotency_key: str) -> None:
    """Expire the stored outcome now, after checking that it has the test's TTL."""
    store = domain.idempotency_store
    key = store._key(idempotency_key)
    assert 0 < store._redis.ttl(key) <= TTL_SECONDS
    store._redis.pexpire(key, 0)


class TestFailureRecovery:
    def test_failed_sync_processing_allows_retry(self, test_domain):
        test_domain.config["idempotency"]["error_ttl"] = TTL_SECONDS
        test_domain._idempotency_store = None

        activate_fail_once["should_fail"] = True
        test_domain.register(Activate)
        test_domain.register(ActivateHandlers)
        test_domain.init(traverse=False)

        identifier = str(uuid4())

        with pytest.raises(RuntimeError, match="Transient error"):
            test_domain.process(
                Activate(user_id=identifier),
                idempotency_key="fail-retry-key",
            )

        _expire(test_domain, "fail-retry-key")

        result = test_domain.process(
            Activate(user_id=identifier),
            idempotency_key="fail-retry-key",
        )
        assert result["status"] == "success"


class TestTTLExpiry:
    def test_idempotency_store_ttl_expiry(self, test_domain):
        test_domain.config["idempotency"]["ttl"] = TTL_SECONDS
        test_domain._idempotency_store = None

        identifier = str(uuid4())

        test_domain.process(
            Register(user_id=identifier, email="a@example.com"),
            idempotency_key="ttl-key",
        )
        assert call_counter == 1

        _expire(test_domain, "ttl-key")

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
        test_domain.config["idempotency"]["error_ttl"] = TTL_SECONDS
        test_domain._idempotency_store = None

        update_email_fail_flag["should_fail"] = True
        test_domain.register(UpdateEmail)
        test_domain.register(UpdateEmailHandlers)
        test_domain.init(traverse=False)

        identifier = str(uuid4())

        with pytest.raises(RuntimeError, match="DB connection lost"):
            test_domain.process(
                UpdateEmail(user_id=identifier, email="new@example.com"),
                idempotency_key="fail-flow-1",
            )

        _expire(test_domain, "fail-flow-1")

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
        test_domain.register(ChargePayment)
        test_domain.register(ChargePaymentHandlers)
        test_domain.init(traverse=False)

        identifier = str(uuid4())
        result = test_domain.process(
            ChargePayment(user_id=identifier, amount="99.99"),
            idempotency_key="stripe-key-abc123",
        )

        assert result["external_key"] == "stripe-key-abc123"
        assert result["amount"] == "99.99"


class WalletOpened(Event, part_of="Wallet"):
    wallet_id: str | None = None


class Wallet(Aggregate, event_sourced=True):
    wallet_id: str = auto(identifier=True)

    @apply
    def opened(self, event: WalletOpened) -> None:
        self.wallet_id = event.wallet_id


class TestAKeyWhoseCommandIsLost:
    """A command whose outbox row could not be saved is submitted again under its key."""

    @staticmethod
    def _init_outbox(domain):
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["command_processing"] = "async"
        domain.config["event_processing"] = "async"
        domain.register(Wallet)
        domain.register(WalletOpened)
        domain.init(traverse=False)

    @pytest.fixture
    def outbox_domain(self, test_domain):
        self._init_outbox(test_domain)
        return test_domain

    @pytest.fixture
    def broken_outbox(self, monkeypatch):
        def fail(rows):
            if rows:
                raise RuntimeError("database is down")

        with monkeypatch.context() as patch:
            patch.setattr(unit_of_work, "_save_outbox_rows", fail)
            yield patch

    @staticmethod
    def _submit(domain):
        command = Register(user_id="1", email="a@example.com")
        return domain.process(command, idempotency_key="lost")

    def _assert_a_repeat_queues_the_command(self, domain):
        assert domain.idempotency_store.check("lost") is None
        self._submit(domain)
        (row,) = domain._get_outbox_repo("default").query.all().items
        assert row.type == Register.__type__
        assert domain.idempotency_store.check("lost")["status"] == ACCEPTED

    def test_in_a_commit_that_stands(self, outbox_domain, broken_outbox):
        with UnitOfWork():
            wallet = Wallet(wallet_id="W1")
            wallet.raise_(WalletOpened(wallet_id="W1"))
            outbox_domain.repository_for(Wallet).add(wallet)
            self._submit(outbox_domain)

        broken_outbox.undo()
        self._assert_a_repeat_queues_the_command(outbox_domain)

    def test_only_the_command_of_the_failed_database_is_lost(
        self, test_domain, monkeypatch, caplog
    ):
        class LedgerOpened(Event, part_of="Ledger"):
            ledger_id: str | None = None

        class Ledger(Aggregate, event_sourced=True, database="ledgers"):
            ledger_id: str = auto(identifier=True)

            @apply
            def opened(self, event: LedgerOpened) -> None:
                self.ledger_id = event.ledger_id

        class AuditLedger(Command, part_of=Ledger):
            ledger_id: str = field(identifier=True)

        test_domain.config["databases"]["ledgers"] = {"provider": "memory"}
        for element in (Ledger, LedgerOpened, AuditLedger):
            test_domain.register(element)
        self._init_outbox(test_domain)

        def fail(session):
            raise RuntimeError("ledgers is down")

        # ``default`` commits before ``ledgers``.
        monkeypatch.setattr(test_domain.databases["ledgers"], "_commit", fail)

        with caplog.at_level(logging.ERROR), UnitOfWork():
            wallet = Wallet(wallet_id="W1")
            wallet.raise_(WalletOpened(wallet_id="W1"))
            test_domain.repository_for(Wallet).add(wallet)
            ledger = Ledger(ledger_id="L1")
            ledger.raise_(LedgerOpened(ledger_id="L1"))
            test_domain.repository_for(Ledger).add(ledger)
            self._submit(test_domain)
            test_domain.process(AuditLedger(ledger_id="L1"), idempotency_key="audit")

        store = test_domain.idempotency_store
        assert store.check("lost")["status"] == ACCEPTED
        assert store.check("audit") is None
        (audit,) = test_domain.event_store.read("test::ledger:command")
        (record,) = [r for r in caplog.records if r.msg == "uow.queued_commands_lost"]
        assert record.command_ids == [audit.metadata.headers.id]

        self._submit(test_domain)
        rows = test_domain._get_outbox_repo("default").query.all().items
        assert [row.type for row in rows].count(Register.__type__) == 1

    def test_after_the_commit_of_another_domain(self, outbox_domain, broken_outbox):
        shop = Domain(name="Shop")
        shop.init(traverse=False)
        try:
            with shop.domain_context(), UnitOfWork(), outbox_domain.domain_context():
                self._submit(outbox_domain)
        finally:
            shop.close()

        broken_outbox.undo()
        self._assert_a_repeat_queues_the_command(outbox_domain)

    def test_outside_a_unit_of_work(self, outbox_domain, broken_outbox):
        with pytest.raises(TransactionError):
            self._submit(outbox_domain)

        broken_outbox.undo()
        self._assert_a_repeat_queues_the_command(outbox_domain)
