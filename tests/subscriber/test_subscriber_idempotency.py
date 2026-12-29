"""Consume-side idempotency for broker subscribers (ADR-0017).

A subscriber declared with ``idempotent=True`` records a
``(metadata.headers.id, subscriber fqn)`` marker in its ``provider``, in the same
UnitOfWork as its writes, so a redelivered payload is applied once. The engine
path (``Engine.handle_broker_message``) and the sync path
(``Broker.publish``) behave the same.
"""

import asyncio
import logging
from datetime import UTC, datetime, timedelta

import pytest

from protean import Aggregate, Subscriber
from protean.domain import Processing
from protean.exceptions import ConfigurationError, InsufficientDataError
from protean.fields import field
from protean.server import Engine
from protean.utils import fqn
from protean.utils.consume_idempotency import (
    MESSAGE_ID_MAX_LENGTH,
    cleanup_processed_messages,
)
from protean.utils.globals import current_domain
from tests.shared import FrozenClock

STREAM = "payments"
MESSAGE_ID = "billing::payment-42-0"


class Receipt(Aggregate):
    reference: str | None = field(max_length=50, default=None)


class RecordReceipt(Subscriber, stream=STREAM, idempotent=True):
    calls: list[dict] = []

    def __call__(self, payload: dict) -> None:
        type(self).calls.append(payload)
        current_domain.repository_for(Receipt).add(
            Receipt(reference=payload["reference"])
        )


class RecordReceiptWithoutIdempotency(RecordReceipt, stream=STREAM):
    pass


class AuditReceipt(Subscriber, stream=STREAM):
    calls: list[dict] = []

    def __call__(self, payload: dict) -> None:
        type(self).calls.append(payload)


class IdempotentAuditReceipt(AuditReceipt, stream=STREAM, idempotent=True):
    pass


class AuditReceiptOnOtherDatabase(
    AuditReceipt, stream=STREAM, idempotent=True, database="other"
):
    pass


class AuditReceiptOnMissingDatabase(
    AuditReceipt, stream=STREAM, idempotent=True, database="missing"
):
    pass


class AuditReceiptOnLegacyDatabase(
    AuditReceipt, stream=STREAM, idempotent=True, database="legacy"
):
    pass


class AuditReceiptWithoutIdempotencyOnMissingDatabase(
    AuditReceipt, stream=STREAM, database="missing"
):
    pass


class SaveThenFail(Subscriber, stream=STREAM, idempotent=True):
    calls: list[dict] = []

    def __call__(self, payload: dict) -> None:
        type(self).calls.append(payload)
        current_domain.repository_for(Receipt).add(
            Receipt(reference=payload["reference"])
        )
        raise RuntimeError("downstream failure")


class SeesItsMarker(Subscriber, stream=STREAM, idempotent=True):
    marked_during_call: list[bool] = []

    def __call__(self, payload: dict) -> None:
        repo = current_domain._get_processed_message_repo("default")
        type(self).marked_during_call.append(
            repo.is_processed(payload["metadata"]["headers"]["id"], fqn(type(self)))
        )


class RecordingErrors(Subscriber, stream=STREAM, idempotent=True):
    calls: list[dict] = []
    errors: list[Exception] = []

    def __call__(self, payload: dict) -> None:
        type(self).calls.append(payload)

    @classmethod
    def handle_error(cls, exc: Exception, message: dict) -> None:
        cls.errors.append(exc)


class RecordingErrorsWithoutIdempotency(RecordingErrors, stream=STREAM):
    pass


@pytest.fixture(autouse=True)
def _reset_state(test_domain):
    # The tests store the markers and receipts in the memory provider for every
    # database the run targets. They cover delivery only.
    test_domain.config["databases"]["default"] = {"provider": "memory"}
    for cls in (
        RecordReceipt,
        RecordReceiptWithoutIdempotency,
        AuditReceipt,
        IdempotentAuditReceipt,
        AuditReceiptOnOtherDatabase,
        AuditReceiptOnMissingDatabase,
        AuditReceiptOnLegacyDatabase,
        AuditReceiptWithoutIdempotencyOnMissingDatabase,
        SaveThenFail,
        RecordingErrors,
        RecordingErrorsWithoutIdempotency,
    ):
        cls.calls = []
    RecordingErrors.errors = []
    RecordingErrorsWithoutIdempotency.errors = []
    SeesItsMarker.marked_during_call = []
    yield


def _payload(message_id: str | None = MESSAGE_ID, reference: str = "r-1") -> dict:
    payload: dict = {"reference": reference}
    if message_id is not None:
        payload["metadata"] = {"headers": {"id": message_id}}
    return payload


def _register(test_domain, *subscribers) -> None:
    test_domain.register(Receipt)
    for subscriber_cls in subscribers:
        test_domain.register(subscriber_cls)
    test_domain.init(traverse=False)


def _deliver(test_domain, subscriber_cls, payload: dict) -> bool:
    engine = Engine(domain=test_domain, test_mode=True)
    return asyncio.run(
        engine.handle_broker_message(
            subscriber_cls, payload, message_id="broker-1", stream=STREAM
        )
    )


def _publish(test_domain, payload: dict) -> None:
    test_domain.config["message_processing"] = Processing.SYNC.value
    test_domain.brokers["default"].publish(STREAM, payload)


def _receipts(test_domain) -> list:
    return test_domain.repository_for(Receipt)._dao.query.all().items


def _is_marked(test_domain, provider: str, subscriber_cls, message_id: str) -> bool:
    repo = test_domain._get_processed_message_repo(provider)
    return repo.is_processed(message_id, fqn(subscriber_cls))


class TestOptions:
    def test_defaults_leave_a_subscriber_non_idempotent_on_the_default_provider(
        self, test_domain
    ):
        _register(test_domain, AuditReceipt)

        assert AuditReceipt.meta_.idempotent is False
        assert AuditReceipt.meta_.database == "default"

    def test_class_keywords_set_the_options_on_the_subscriber(self, test_domain):
        test_domain.config["databases"]["other"] = {"provider": "memory"}
        _register(test_domain, AuditReceiptOnOtherDatabase)

        assert AuditReceiptOnOtherDatabase.meta_.idempotent is True
        assert AuditReceiptOnOtherDatabase.meta_.database == "other"


class TestMarkerStorage:
    def test_marker_is_written_to_the_default_provider(self, test_domain):
        _register(test_domain, RecordReceipt)

        assert _deliver(test_domain, RecordReceipt, _payload()) is True

        assert _is_marked(test_domain, "default", RecordReceipt, MESSAGE_ID)
        assert [r.reference for r in _receipts(test_domain)] == ["r-1"]

    def test_marker_is_written_to_the_named_provider_only(self, test_domain):
        test_domain.config["databases"]["other"] = {"provider": "memory"}
        _register(test_domain, AuditReceiptOnOtherDatabase)

        assert _deliver(test_domain, AuditReceiptOnOtherDatabase, _payload()) is True

        assert _is_marked(test_domain, "other", AuditReceiptOnOtherDatabase, MESSAGE_ID)
        assert not _is_marked(
            test_domain, "default", AuditReceiptOnOtherDatabase, MESSAGE_ID
        )

    def test_marker_tables_exist_after_init_for_an_only_subscriber_domain(
        self, test_domain
    ):
        _register(test_domain, IdempotentAuditReceipt)

        assert "default" in test_domain._infrastructure.processed_message_repos

    def test_no_marker_tables_without_an_idempotent_consumer(self, test_domain):
        _register(test_domain, AuditReceipt)

        assert test_domain.has_idempotent_consumers is False
        assert test_domain._infrastructure.processed_message_repos == {}

    def test_marker_tables_exist_for_every_named_provider(self, test_domain):
        test_domain.config["databases"]["other"] = {"provider": "memory"}
        test_domain.register(Receipt)
        test_domain.register(RecordReceipt)
        test_domain.register(AuditReceiptOnOtherDatabase)
        test_domain.init(traverse=False)

        repos = test_domain._infrastructure.processed_message_repos
        assert {"default", "other"} <= set(repos)

    def test_cleanup_prunes_an_old_subscriber_marker(self, test_domain):
        _register(test_domain, IdempotentAuditReceipt)
        clock = FrozenClock(datetime.now(UTC))
        test_domain.clock = clock
        _deliver(test_domain, IdempotentAuditReceipt, _payload())
        assert _is_marked(test_domain, "default", IdempotentAuditReceipt, MESSAGE_ID)

        clock.advance(timedelta(days=8))

        assert cleanup_processed_messages(test_domain) == 1
        assert not _is_marked(
            test_domain, "default", IdempotentAuditReceipt, MESSAGE_ID
        )


class TestProviderValidation:
    def test_init_rejects_an_unknown_provider(self, test_domain):
        test_domain.register(AuditReceiptOnMissingDatabase)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert "AuditReceiptOnMissingDatabase" in str(exc.value)
        assert "`missing`" in str(exc.value)
        assert "not configured" in str(exc.value)

    def test_init_rejects_an_unmanaged_provider(self, test_domain):
        test_domain.config["databases"]["legacy"] = {
            "provider": "memory",
            "managed": False,
        }
        test_domain.register(AuditReceiptOnLegacyDatabase)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        assert "AuditReceiptOnLegacyDatabase" in str(exc.value)
        assert "`legacy`" in str(exc.value)
        assert "not managed" in str(exc.value)

    def test_init_accepts_a_managed_provider(self, test_domain):
        test_domain.config["databases"]["other"] = {"provider": "memory"}
        test_domain.register(AuditReceiptOnOtherDatabase)

        test_domain.init(traverse=False)

        assert test_domain.databases["other"]._managed is True

    def test_init_ignores_the_provider_of_a_non_idempotent_subscriber(
        self, test_domain
    ):
        test_domain.register(AuditReceiptWithoutIdempotencyOnMissingDatabase)

        test_domain.init(traverse=False)

        assert AuditReceiptWithoutIdempotencyOnMissingDatabase.meta_.database == (
            "missing"
        )


class TestEngineDelivery:
    def test_redelivery_is_applied_once(self, test_domain):
        _register(test_domain, RecordReceipt)

        assert _deliver(test_domain, RecordReceipt, _payload()) is True
        assert _deliver(test_domain, RecordReceipt, _payload()) is True

        assert len(RecordReceipt.calls) == 1
        assert len(_receipts(test_domain)) == 1

    def test_redelivery_is_applied_twice_without_the_option(self, test_domain):
        _register(test_domain, RecordReceiptWithoutIdempotency)

        _deliver(test_domain, RecordReceiptWithoutIdempotency, _payload())
        _deliver(test_domain, RecordReceiptWithoutIdempotency, _payload())

        assert len(RecordReceiptWithoutIdempotency.calls) == 2
        assert len(_receipts(test_domain)) == 2

    def test_a_raise_rolls_back_the_writes_and_leaves_no_marker(self, test_domain):
        _register(test_domain, SaveThenFail)

        assert _deliver(test_domain, SaveThenFail, _payload()) is False

        assert _receipts(test_domain) == []
        assert not _is_marked(test_domain, "default", SaveThenFail, MESSAGE_ID)

        assert _deliver(test_domain, SaveThenFail, _payload()) is False
        assert len(SaveThenFail.calls) == 2

    def test_the_marker_is_written_after_the_subscriber_returns(self, test_domain):
        _register(test_domain, SeesItsMarker)

        assert _deliver(test_domain, SeesItsMarker, _payload()) is True

        assert SeesItsMarker.marked_during_call == [False]
        assert _is_marked(test_domain, "default", SeesItsMarker, MESSAGE_ID)

    def test_two_subscribers_on_one_stream_each_apply_once(self, test_domain):
        _register(test_domain, RecordReceipt, IdempotentAuditReceipt)

        for _ in range(2):
            _deliver(test_domain, RecordReceipt, _payload())
            _deliver(test_domain, IdempotentAuditReceipt, _payload())

        assert len(RecordReceipt.calls) == 1
        assert len(IdempotentAuditReceipt.calls) == 1
        assert fqn(RecordReceipt) != fqn(IdempotentAuditReceipt)
        assert _is_marked(test_domain, "default", RecordReceipt, MESSAGE_ID)
        assert _is_marked(test_domain, "default", IdempotentAuditReceipt, MESSAGE_ID)

    @pytest.mark.parametrize(
        "payload",
        [
            {"reference": "r-1"},
            {"reference": "r-1", "metadata": {"headers": {}}},
            {"reference": "r-1", "metadata": {"headers": {"id": "   "}}},
            {"reference": "r-1", "metadata": {"headers": {"id": 42}}},
        ],
        ids=["no-metadata", "headers-without-id", "blank-id", "non-string-id"],
    )
    def test_a_payload_without_an_id_is_an_error(self, test_domain, caplog, payload):
        _register(test_domain, RecordingErrors)

        with caplog.at_level(logging.ERROR):
            # The broker delivery id is passed and must not stand in as the key.
            result = _deliver(test_domain, RecordingErrors, payload)

        assert result is False
        assert RecordingErrors.calls == []
        assert len(RecordingErrors.errors) == 1
        assert isinstance(RecordingErrors.errors[0], InsufficientDataError)
        messages = [
            r.getMessage() for r in caplog.records if r.levelno == logging.ERROR
        ]
        assert any(
            fqn(RecordingErrors) in m and "metadata.headers.id" in m for m in messages
        )
        assert not _is_marked(test_domain, "default", RecordingErrors, "broker-1")

    def test_an_over_long_id_is_an_error(self, test_domain, caplog):
        _register(test_domain, RecordingErrors)
        long_id = "x" * (MESSAGE_ID_MAX_LENGTH + 1)

        with caplog.at_level(logging.ERROR):
            result = _deliver(test_domain, RecordingErrors, _payload(long_id))

        assert result is False
        assert RecordingErrors.calls == []
        assert len(RecordingErrors.errors) == 1
        assert isinstance(RecordingErrors.errors[0], InsufficientDataError)
        assert f"longer than {MESSAGE_ID_MAX_LENGTH} characters" in str(
            RecordingErrors.errors[0]
        )
        messages = [
            r.getMessage() for r in caplog.records if r.levelno == logging.ERROR
        ]
        assert any(fqn(RecordingErrors) in m and "longer than" in m for m in messages)

    def test_an_id_at_the_length_limit_is_applied_once(self, test_domain):
        _register(test_domain, RecordingErrors)
        limit_id = "x" * MESSAGE_ID_MAX_LENGTH

        assert _deliver(test_domain, RecordingErrors, _payload(limit_id)) is True
        assert _deliver(test_domain, RecordingErrors, _payload(limit_id)) is True

        assert len(RecordingErrors.calls) == 1
        assert RecordingErrors.errors == []
        assert _is_marked(test_domain, "default", RecordingErrors, limit_id)

    def test_a_payload_without_an_id_runs_without_the_option(self, test_domain):
        _register(test_domain, RecordingErrorsWithoutIdempotency)

        assert (
            _deliver(
                test_domain, RecordingErrorsWithoutIdempotency, {"reference": "r-1"}
            )
            is True
        )

        assert RecordingErrorsWithoutIdempotency.calls == [{"reference": "r-1"}]


class TestSyncDelivery:
    def test_republish_is_applied_once(self, test_domain):
        _register(test_domain, RecordReceipt)

        _publish(test_domain, _payload())
        _publish(test_domain, _payload())

        assert len(RecordReceipt.calls) == 1
        assert len(_receipts(test_domain)) == 1
        assert _is_marked(test_domain, "default", RecordReceipt, MESSAGE_ID)

    def test_republish_is_applied_twice_without_the_option(self, test_domain):
        _register(test_domain, RecordReceiptWithoutIdempotency)

        _publish(test_domain, _payload())
        _publish(test_domain, _payload())

        assert len(RecordReceiptWithoutIdempotency.calls) == 2

    def test_a_raise_rolls_back_the_writes_and_leaves_no_marker(self, test_domain):
        _register(test_domain, SaveThenFail)

        with pytest.raises(RuntimeError, match="downstream failure"):
            _publish(test_domain, _payload())

        assert _receipts(test_domain) == []
        assert not _is_marked(test_domain, "default", SaveThenFail, MESSAGE_ID)

    def test_a_payload_without_an_id_raises(self, test_domain):
        _register(test_domain, RecordingErrors)

        with pytest.raises(InsufficientDataError, match=r"metadata\.headers\.id"):
            _publish(test_domain, {"reference": "r-1"})

        assert RecordingErrors.calls == []

    def test_an_over_long_id_raises(self, test_domain):
        _register(test_domain, RecordingErrors)

        with pytest.raises(InsufficientDataError, match="longer than"):
            _publish(test_domain, _payload("x" * (MESSAGE_ID_MAX_LENGTH + 1)))

        assert RecordingErrors.calls == []

    def test_a_payload_without_an_id_runs_without_the_option(self, test_domain):
        _register(test_domain, RecordingErrorsWithoutIdempotency)

        _publish(test_domain, {"reference": "r-1"})

        assert RecordingErrorsWithoutIdempotency.calls == [{"reference": "r-1"}]
