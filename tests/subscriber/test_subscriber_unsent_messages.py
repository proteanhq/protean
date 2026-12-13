"""An idempotent subscriber's broker messages survive a failed send (ADR-0017).

The marker stores the messages the subscriber queued, and a second write clears
them once the unit of work has sent them. A redelivery that finds them on the
marker sends them and does not call the subscriber.
"""

import logging
from datetime import UTC, datetime

import pytest

from protean.core.subscriber import BaseSubscriber
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import TransactionError
from protean.utils import fqn
from protean.utils.consume_idempotency import dispatch_to_subscriber
from protean.utils.globals import current_domain

IN = "in"
OUT = "out"
MESSAGE_ID = "msg-1"
PAYLOAD = {"data": {}, "metadata": {"headers": {"id": MESSAGE_ID}}}


class Forward(BaseSubscriber):
    calls: list[dict] = []

    def __call__(self, payload: dict) -> None:
        type(self).calls.append(payload)
        current_domain.brokers["default"].publish(OUT, {"n": 1})


class ForwardNothing(BaseSubscriber):
    calls: list[dict] = []

    def __call__(self, payload: dict) -> None:
        type(self).calls.append(payload)


class ForwardInner(BaseSubscriber):
    def __call__(self, payload: dict) -> None:
        current_domain.brokers["default"].publish(OUT, {"inner": 1})


class ForwardToSecondary(BaseSubscriber):
    def __call__(self, payload: dict) -> None:
        current_domain.brokers["secondary"].publish(OUT, {"to": "secondary"})


class ForwardThroughDomainBrokers(BaseSubscriber):
    def __call__(self, payload: dict) -> None:
        current_domain.brokers.publish(OUT, {"via": "domain"})


class ForwardATimestamp(BaseSubscriber):
    def __call__(self, payload: dict) -> None:
        current_domain.brokers["default"].publish(
            OUT, {"at": datetime(2026, 12, 12, 17, 0, tzinfo=UTC)}
        )


@pytest.fixture(autouse=True)
def _reset_calls():
    Forward.calls = []
    ForwardNothing.calls = []


def _register(test_domain, *subscribers) -> None:
    test_domain.config["brokers"]["secondary"] = {"provider": "inline"}
    for subscriber_cls in subscribers:
        test_domain.register(subscriber_cls, stream=IN, idempotent=True)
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


def _marker(test_domain, subscriber_cls):
    repo = test_domain._get_processed_message_repo("default")
    marker = repo.find_marker(MESSAGE_ID, fqn(subscriber_cls))
    assert marker is not None
    return marker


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


@pytest.mark.database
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

        assert _marker(test_domain, Forward).unsent_messages == [
            {"stream": OUT, "message": {"n": 1}, "broker": "default"}
        ]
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

        assert _marker(test_domain, ForwardInner).unsent_messages == [
            {"stream": OUT, "message": {"inner": 1}, "broker": "default"}
        ]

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
        assert _marker(test_domain, ForwardToSecondary).unsent_messages == [
            {"stream": OUT, "message": {"to": "secondary"}, "broker": "secondary"}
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
        assert _marker(test_domain, ForwardThroughDomainBrokers).unsent_messages == [
            {"stream": OUT, "message": {"via": "domain"}, "broker": None}
        ]
        dispatch_to_subscriber(ForwardThroughDomainBrokers, PAYLOAD)

        assert _sent(test_domain) == [{"via": "domain"}]

    def test_a_timestamp_is_stored_as_an_iso_string(self, test_domain, monkeypatch):
        _register(test_domain, ForwardATimestamp)
        _fail_next_publish(test_domain, monkeypatch)

        with pytest.raises(TransactionError):
            dispatch_to_subscriber(ForwardATimestamp, PAYLOAD)

        assert _marker(test_domain, ForwardATimestamp).unsent_messages == [
            {
                "stream": OUT,
                "message": {"at": "2026-12-12T17:00:00Z"},
                "broker": "default",
            }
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
        assert _marker(test_domain, Forward).unsent_messages == [
            {"stream": OUT, "message": {"n": 1}, "broker": "default"}
        ]
