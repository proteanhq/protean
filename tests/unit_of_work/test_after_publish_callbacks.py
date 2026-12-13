"""The unit of work runs its after-publish callbacks only after a successful send."""

import logging

import pytest

from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import TransactionError
from protean.utils.globals import current_domain


def _fail_publish(test_domain, monkeypatch):
    def publish(stream, message):
        raise RuntimeError("broker down")

    monkeypatch.setattr(test_domain.brokers["default"]._adapter, "publish", publish)


class TestAfterPublishCallbacks:
    def test_callbacks_run_after_the_messages_are_sent(self, test_domain):
        adapter = test_domain.brokers["default"]._adapter
        seen: list[list[dict]] = []

        with UnitOfWork() as uow:
            current_domain.brokers["default"].publish("out", {"n": 1})
            uow._after_publish.append(
                lambda: seen.append(
                    [m.payload for m in adapter.read("out", "check", 100)]
                )
            )

        assert seen == [[{"n": 1}]]

    def test_callbacks_do_not_run_when_the_send_fails(self, test_domain, monkeypatch):
        _fail_publish(test_domain, monkeypatch)
        ran: list[bool] = []

        with pytest.raises(TransactionError):
            with UnitOfWork() as uow:
                current_domain.brokers["default"].publish("out", {"n": 1})
                uow._after_publish.append(lambda: ran.append(True))

        assert ran == []

    def test_callbacks_do_not_run_on_a_rollback(self, test_domain):
        ran: list[bool] = []

        with pytest.raises(RuntimeError):
            with UnitOfWork() as uow:
                uow._after_publish.append(lambda: ran.append(True))
                raise RuntimeError("handler failed")

        assert ran == []
        assert uow._after_publish == []

    def test_a_raising_callback_is_logged_and_the_commit_stands(
        self, test_domain, caplog
    ):
        adapter = test_domain.brokers["default"]._adapter

        def fail():
            raise RuntimeError("clear failed")

        with caplog.at_level(logging.ERROR, logger="protean.core.unit_of_work"):
            with UnitOfWork() as uow:
                current_domain.brokers["default"].publish("out", {"n": 1})
                uow._after_publish.append(fail)

        assert [m.payload for m in adapter.read("out", "check", 100)] == [{"n": 1}]
        assert "uow.after_publish_callback_failed" in caplog.text
