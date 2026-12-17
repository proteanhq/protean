"""An idempotent subscriber's broker messages survive a failed send (ADR-0017).

The marker stores the messages the subscriber queued, and a second write clears
them once the unit of work has sent them. A redelivery that finds them on the
marker sends them and does not call the subscriber.
"""

import json
import logging
from datetime import UTC, datetime, timedelta

import pytest

from protean import Subscriber
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import TransactionError
from protean.utils import fqn
from protean.utils.consume_idempotency import ProcessedMessage, dispatch_to_subscriber
from protean.utils.globals import current_domain

IN = "in"
OUT = "out"
MESSAGE_ID = "msg-1"
PAYLOAD = {"data": {}, "metadata": {"headers": {"id": MESSAGE_ID}}}


class Forward(Subscriber, stream=IN, idempotent=True):
    calls: list[dict] = []

    def __call__(self, payload: dict) -> None:
        type(self).calls.append(payload)
        current_domain.brokers["default"].publish(OUT, {"n": 1})


class ForwardNothing(Subscriber, stream=IN, idempotent=True):
    calls: list[dict] = []

    def __call__(self, payload: dict) -> None:
        type(self).calls.append(payload)


class ForwardInner(Subscriber, stream=IN, idempotent=True):
    def __call__(self, payload: dict) -> None:
        current_domain.brokers["default"].publish(OUT, {"inner": 1})


class ForwardTwo(Subscriber, stream=IN, idempotent=True):
    def __call__(self, payload: dict) -> None:
        current_domain.brokers["default"].publish(OUT, {"n": 1})
        current_domain.brokers["default"].publish(OUT, {"n": 2})


class Outer(Subscriber, stream=IN, idempotent=True):
    """Publish one message and hand the payload to ``ForwardInner``."""

    calls: list[dict] = []

    def __call__(self, payload: dict) -> None:
        type(self).calls.append(payload)
        current_domain.brokers["default"].publish(OUT, {"outer": 1})
        dispatch_to_subscriber(ForwardInner, payload)


class OuterOnSecondary(Subscriber, stream=IN, idempotent=True, database="secondary"):
    """``Outer`` with its marker in the ``secondary`` database."""

    def __call__(self, payload: dict) -> None:
        current_domain.brokers["default"].publish(OUT, {"outer": 1})
        dispatch_to_subscriber(ForwardInner, payload)


class AroundSecondary(Subscriber, stream=IN, idempotent=True):
    """Hand the payload to ``OuterOnSecondary``."""

    def __call__(self, payload: dict) -> None:
        dispatch_to_subscriber(OuterOnSecondary, payload)


class Echo(Subscriber, stream=IN, idempotent=True):
    """Publish the payload it receives back to its own stream."""

    calls: list[dict] = []

    def __call__(self, payload: dict) -> None:
        type(self).calls.append(payload)
        current_domain.brokers["default"].publish(IN, payload)


class ForwardToSecondary(Subscriber, stream=IN, idempotent=True):
    def __call__(self, payload: dict) -> None:
        current_domain.brokers["secondary"].publish(OUT, {"to": "secondary"})


class ForwardThroughDomainBrokers(Subscriber, stream=IN, idempotent=True):
    def __call__(self, payload: dict) -> None:
        current_domain.brokers.publish(OUT, {"via": "domain"})


class ForwardATimestamp(Subscriber, stream=IN, idempotent=True):
    def __call__(self, payload: dict) -> None:
        current_domain.brokers["default"].publish(
            OUT, {"at": datetime(2026, 12, 12, 17, 0, tzinfo=UTC)}
        )


@pytest.fixture(autouse=True)
def _reset_calls():
    Forward.calls = []
    ForwardNothing.calls = []
    Outer.calls = []
    Echo.calls = []


def _register(test_domain, *subscribers) -> None:
    test_domain.config["brokers"]["secondary"] = {"provider": "inline"}
    for subscriber_cls in subscribers:
        test_domain.register(subscriber_cls)
    test_domain.init(traverse=False)
    # The ``db`` fixture creates the tables before the registration.
    test_domain.setup_database()


def _fail_next_publish(test_domain, monkeypatch, broker_name: str = "default"):
    """Make the broker adapter's next ``publish`` raise, and the ones after send."""
    adapter = test_domain.brokers[broker_name]._adapter
    send = adapter.publish
    failures = {"left": 1}

    def publish(stream, message):
        if failures["left"]:
            failures["left"] -= 1
            raise RuntimeError("broker down")
        return send(stream, message)

    monkeypatch.setattr(adapter, "publish", publish)


def _sent(test_domain, broker_name: str = "default") -> list[dict]:
    adapter = test_domain.brokers[broker_name]._adapter
    return [message.payload for message in adapter.read(OUT, "check", 100)]


def _marker(test_domain, subscriber_cls, database: str = "default"):
    repo = test_domain._get_processed_message_repo(database)
    marker = repo.find_marker(MESSAGE_ID, fqn(subscriber_cls))
    assert marker is not None
    return marker


def _stored(
    test_domain, subscriber_cls, database: str = "default"
) -> list[tuple] | None:
    """Return the marker's unsent messages as ``(stream, payload, broker)``."""
    unsent = _marker(test_domain, subscriber_cls, database).unsent_messages
    if unsent is None:
        return None
    return [(m["stream"], json.loads(m["message"]), m["broker"]) for m in unsent]


def _store_marker(test_domain, subscriber_cls, messages) -> None:
    """Store the marker a crash after the commit and before the send leaves."""
    repo = test_domain._get_processed_message_repo("default")
    with UnitOfWork():
        repo.mark(MESSAGE_ID, fqn(subscriber_cls), messages)


def _count_clears(test_domain, monkeypatch) -> list[tuple[str, str]]:
    repo = test_domain._get_processed_message_repo("default")
    clear = repo.clear_unsent
    cleared: list[tuple[str, str]] = []

    def record(message_id, handler):
        cleared.append((message_id, handler))
        clear(message_id, handler)

    monkeypatch.setattr(repo, "clear_unsent", record)
    return cleared


@pytest.mark.transactional
class TestUnsentMessages:
    def test_a_failed_send_is_sent_on_the_redelivery(self, test_domain, monkeypatch):
        _register(test_domain, Forward)
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(Forward, PAYLOAD)
        dispatch_to_subscriber(Forward, PAYLOAD)

        assert _sent(test_domain) == [{"n": 1}]
        assert len(Forward.calls) == 1
        assert _marker(test_domain, Forward).unsent_messages is None

    def test_a_sent_message_leaves_the_marker_empty(self, test_domain):
        _register(test_domain, Forward)

        dispatch_to_subscriber(Forward, PAYLOAD)

        assert _sent(test_domain) == [{"n": 1}]
        assert _marker(test_domain, Forward).unsent_messages is None

    def test_a_stored_message_is_sent_without_calling_the_subscriber(self, test_domain):
        _register(test_domain, Forward)
        _store_marker(test_domain, Forward, [(OUT, {"n": 1}, "default")])

        dispatch_to_subscriber(Forward, PAYLOAD)

        assert _sent(test_domain) == [{"n": 1}]
        assert Forward.calls == []
        assert _marker(test_domain, Forward).unsent_messages is None

    def test_a_failed_resend_keeps_the_stored_message(self, test_domain, monkeypatch):
        _register(test_domain, Forward)
        _store_marker(test_domain, Forward, [(OUT, {"n": 1}, "default")])
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(Forward, PAYLOAD)

        assert _stored(test_domain, Forward) == [(OUT, {"n": 1}, "default")]
        assert Forward.calls == []

    def test_the_marker_holds_only_the_subscriber_messages(
        self, test_domain, monkeypatch
    ):
        _register(test_domain, ForwardInner)
        # The failed send leaves the marker's messages as the commit wrote them.
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            with UnitOfWork():
                current_domain.brokers["default"].publish(OUT, {"outer": 1})
                dispatch_to_subscriber(ForwardInner, PAYLOAD)

        assert _stored(test_domain, ForwardInner) == [(OUT, {"inner": 1}, "default")]

    def test_a_nested_redelivery_sends_with_the_outer_commit(self, test_domain):
        _register(test_domain, Forward)
        _store_marker(test_domain, Forward, [(OUT, {"n": 1}, "default")])

        with UnitOfWork():
            current_domain.brokers["default"].publish(OUT, {"outer": 1})
            dispatch_to_subscriber(Forward, PAYLOAD)

        assert _sent(test_domain) == [{"outer": 1}, {"n": 1}]
        assert _marker(test_domain, Forward).unsent_messages is None

    def test_a_subscriber_that_publishes_nothing_needs_no_clear(
        self, test_domain, monkeypatch
    ):
        _register(test_domain, ForwardNothing)
        cleared = _count_clears(test_domain, monkeypatch)

        dispatch_to_subscriber(ForwardNothing, PAYLOAD)

        assert len(ForwardNothing.calls) == 1
        assert _marker(test_domain, ForwardNothing).unsent_messages is None
        assert cleared == []

    def test_a_subscriber_that_publishes_gets_one_clear(self, test_domain, monkeypatch):
        _register(test_domain, Forward)
        cleared = _count_clears(test_domain, monkeypatch)

        dispatch_to_subscriber(Forward, PAYLOAD)

        assert cleared == [(MESSAGE_ID, fqn(Forward))]

    def test_a_resend_goes_to_the_named_broker(self, test_domain, monkeypatch):
        _register(test_domain, ForwardToSecondary)
        _fail_next_publish(test_domain, monkeypatch, "secondary")

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(ForwardToSecondary, PAYLOAD)
        assert _stored(test_domain, ForwardToSecondary) == [
            (OUT, {"to": "secondary"}, "secondary")
        ]
        dispatch_to_subscriber(ForwardToSecondary, PAYLOAD)

        assert _sent(test_domain, "secondary") == [{"to": "secondary"}]
        assert _sent(test_domain) == []

    def test_a_resend_without_a_broker_name_goes_to_the_default_broker(
        self, test_domain, monkeypatch
    ):
        _register(test_domain, ForwardThroughDomainBrokers)
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(ForwardThroughDomainBrokers, PAYLOAD)
        assert _stored(test_domain, ForwardThroughDomainBrokers) == [
            (OUT, {"via": "domain"}, None)
        ]
        dispatch_to_subscriber(ForwardThroughDomainBrokers, PAYLOAD)

        assert _sent(test_domain) == [{"via": "domain"}]

    def test_a_timestamp_is_stored_as_an_iso_string(self, test_domain, monkeypatch):
        _register(test_domain, ForwardATimestamp)
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(ForwardATimestamp, PAYLOAD)

        assert _stored(test_domain, ForwardATimestamp) == [
            (OUT, {"at": "2026-12-12T17:00:00Z"}, "default")
        ]

    def test_a_failed_clear_is_logged_and_the_send_stands(
        self, test_domain, monkeypatch, caplog
    ):
        _register(test_domain, Forward)
        repo = test_domain._get_processed_message_repo("default")

        def fail(message_id, handler):
            raise RuntimeError("database down")

        monkeypatch.setattr(repo, "clear_unsent", fail)

        with caplog.at_level(logging.ERROR, logger="protean.core.unit_of_work"):
            dispatch_to_subscriber(Forward, PAYLOAD)

        assert _sent(test_domain) == [{"n": 1}]
        assert "uow.after_publish_callback_failed" in caplog.text
        assert _stored(test_domain, Forward) == [(OUT, {"n": 1}, "default")]

    def test_a_partial_send_sends_every_message_again(self, test_domain, monkeypatch):
        _register(test_domain, ForwardTwo)
        adapter = test_domain.brokers["default"]._adapter
        send = adapter.publish
        attempts = {"n": 0}

        def publish(stream, message):
            attempts["n"] += 1
            if attempts["n"] == 2:
                raise RuntimeError("broker down")
            return send(stream, message)

        monkeypatch.setattr(adapter, "publish", publish)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(ForwardTwo, PAYLOAD)
        dispatch_to_subscriber(ForwardTwo, PAYLOAD)

        assert _sent(test_domain) == [{"n": 1}, {"n": 1}, {"n": 2}]
        assert _stored(test_domain, ForwardTwo) is None

    def test_a_nested_subscriber_leaves_its_messages_to_the_outer_marker(
        self, test_domain, monkeypatch
    ):
        _register(test_domain, Outer, ForwardInner)
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(Outer, PAYLOAD)

        assert _stored(test_domain, Outer) == [
            (OUT, {"outer": 1}, "default"),
            (OUT, {"inner": 1}, "default"),
        ]
        assert _stored(test_domain, ForwardInner) is None

    def test_a_nested_message_is_sent_once_after_a_failed_send(
        self, test_domain, monkeypatch
    ):
        _register(test_domain, Outer, ForwardInner)
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(Outer, PAYLOAD)
        dispatch_to_subscriber(Outer, PAYLOAD)
        dispatch_to_subscriber(ForwardInner, PAYLOAD)

        assert _sent(test_domain) == [{"outer": 1}, {"inner": 1}]
        assert len(Outer.calls) == 1

    def test_a_nested_resend_moves_the_messages_to_the_outer_marker(
        self, test_domain, monkeypatch
    ):
        _register(test_domain, Outer, ForwardInner)
        _store_marker(test_domain, ForwardInner, [(OUT, {"inner": 1}, "default")])
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(Outer, PAYLOAD)

        assert _stored(test_domain, ForwardInner) is None
        assert _stored(test_domain, Outer) == [
            (OUT, {"outer": 1}, "default"),
            (OUT, {"inner": 1}, "default"),
        ]

    def test_a_nested_subscriber_on_another_database_keeps_its_messages(
        self, test_domain, monkeypatch
    ):
        test_domain.config["databases"]["secondary"] = {"provider": "memory"}
        test_domain.register(OuterOnSecondary)
        _register(test_domain, ForwardInner)
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(OuterOnSecondary, PAYLOAD)

        assert _stored(test_domain, ForwardInner) == [(OUT, {"inner": 1}, "default")]
        assert _stored(test_domain, OuterOnSecondary, "secondary") == [
            (OUT, {"outer": 1}, "default"),
            (OUT, {"inner": 1}, "default"),
        ]

    def test_a_subscriber_nested_below_another_database_leaves_its_messages_to_the_outer_marker(
        self, test_domain, monkeypatch
    ):
        test_domain.config["databases"]["secondary"] = {"provider": "memory"}
        test_domain.register(OuterOnSecondary)
        _register(test_domain, AroundSecondary, ForwardInner)
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(AroundSecondary, PAYLOAD)

        assert _stored(test_domain, ForwardInner) is None
        assert _stored(test_domain, AroundSecondary) == [
            (OUT, {"outer": 1}, "default"),
            (OUT, {"inner": 1}, "default"),
        ]

    def test_a_message_dispatched_twice_in_one_unit_of_work_is_sent_once(
        self, test_domain
    ):
        _register(test_domain, Forward)

        with UnitOfWork():
            dispatch_to_subscriber(Forward, PAYLOAD)
            dispatch_to_subscriber(Forward, PAYLOAD)

        assert _sent(test_domain) == [{"n": 1}]
        assert len(Forward.calls) == 1
        assert _stored(test_domain, Forward) is None

    def test_a_stored_message_redelivered_twice_in_one_unit_of_work_is_sent_once(
        self, test_domain
    ):
        _register(test_domain, Forward)
        _store_marker(test_domain, Forward, [(OUT, {"n": 1}, "default")])

        with UnitOfWork():
            dispatch_to_subscriber(Forward, PAYLOAD)
            dispatch_to_subscriber(Forward, PAYLOAD)

        assert _sent(test_domain) == [{"n": 1}]
        assert Forward.calls == []

    def test_a_sync_subscriber_that_republishes_to_its_stream_runs_once(
        self, test_domain
    ):
        test_domain.config["message_processing"] = "sync"
        _register(test_domain, Echo)

        dispatch_to_subscriber(Echo, PAYLOAD)

        assert Echo.calls == [PAYLOAD]
        assert _stored(test_domain, Echo) is None

    def test_a_failed_send_does_not_block_the_next_redelivery_in_the_context(
        self, test_domain, monkeypatch
    ):
        _register(test_domain, Forward)
        _store_marker(test_domain, Forward, [(OUT, {"n": 1}, "default")])
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(Forward, PAYLOAD)
        dispatch_to_subscriber(Forward, PAYLOAD)

        assert _sent(test_domain) == [{"n": 1}]
        assert _stored(test_domain, Forward) is None

    def test_cleanup_deletes_a_marker_that_holds_messages(self, test_domain):
        _register(test_domain, Forward)
        repo = test_domain._get_processed_message_repo("default")
        repo._dao.save(
            ProcessedMessage(
                message_id=MESSAGE_ID,
                handler=fqn(Forward),
                processed_at=datetime.now(UTC) - timedelta(hours=200),
                unsent_messages=[
                    {"stream": OUT, "message": '{"n": 1}', "broker": "default"}
                ],
            )
        )

        assert repo.cleanup_old_markers(retention_hours=168, batch_size=10) == 1
        assert repo.find_marker(MESSAGE_ID, fqn(Forward)) is None

    def test_a_payload_is_stored_as_json_text(self, test_domain, monkeypatch):
        _register(test_domain, Forward)
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(Forward, PAYLOAD)

        assert _marker(test_domain, Forward).unsent_messages == [
            {"stream": OUT, "message": '{"n":1}', "broker": "default"}
        ]
