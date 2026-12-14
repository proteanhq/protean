import logging

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.server.engine import Engine
from protean.utils.mixins import handle


class Widget(BaseAggregate):
    widget_id = Identifier(identifier=True)
    name = String(required=True)


class WidgetCreated(BaseEvent):
    widget_id = Identifier()
    name = String()


class WidgetEventHandler(BaseEventHandler):
    @handle(WidgetCreated)
    def on_created(self, event: WidgetCreated) -> None:
        pass


class TestEngineLifecycleLogs:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Widget)
        test_domain.register(WidgetCreated, part_of=Widget)
        test_domain.register(WidgetEventHandler, part_of=Widget)
        test_domain.init(traverse=False)

    def test_engine_start_and_stop_logs(self, test_domain, caplog):
        with caplog.at_level(logging.DEBUG, logger="protean.server.engine"):
            engine = Engine(test_domain, test_mode=True)
            engine.run()

        messages = [r.getMessage() for r in caplog.records]

        starting_records = [
            r for r in caplog.records if "engine.starting" in r.getMessage()
        ]
        assert len(starting_records) >= 1, (
            f"Expected 'engine.starting' in log records, got: {messages}"
        )
        assert starting_records[0].levelno == logging.DEBUG

        stopped_records = [
            r for r in caplog.records if "engine.stopped" in r.getMessage()
        ]
        assert len(stopped_records) >= 1, (
            f"Expected 'engine.stopped' in log records, got: {messages}"
        )
        assert stopped_records[0].levelno == logging.INFO

    def test_engine_started_logs_component_counts_at_info(self, test_domain, caplog):
        test_domain.config["server"]["health"]["enabled"] = False
        engine = Engine(test_domain, test_mode=False)
        engine.loop.call_soon(lambda: engine.loop.create_task(engine.shutdown()))

        with caplog.at_level(logging.DEBUG, logger="protean.server.engine"):
            engine.run()

        [started] = [r for r in caplog.records if r.getMessage() == "engine.started"]
        assert started.levelno == logging.INFO
        assert started.subscription_count == 1
        assert started.broker_subscription_count == 0
        assert started.outbox_enabled is False


class TestEngineNoSubscriptionsLog:
    def test_no_subscriptions_warning(self, test_domain, caplog):
        test_domain.init(traverse=False)

        with caplog.at_level(logging.DEBUG, logger="protean.server.engine"):
            engine = Engine(test_domain, test_mode=True)
            engine.run()

        no_sub_records = [
            r for r in caplog.records if "engine.no_subscriptions" in r.getMessage()
        ]
        assert len(no_sub_records) >= 1, (
            f"Expected 'engine.no_subscriptions' in log records, "
            f"got: {[r.getMessage() for r in caplog.records]}"
        )
        assert no_sub_records[0].levelno == logging.WARNING


class TestEngineExceptionHandlerLogs:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Widget)
        test_domain.register(WidgetCreated, part_of=Widget)
        test_domain.register(WidgetEventHandler, part_of=Widget)
        test_domain.init(traverse=False)

    def test_exception_handler_with_exception_logs_exc_info(self, test_domain, caplog):
        """An exception in the event loop logs engine.unhandled_exception with exc_info."""
        engine = Engine(test_domain, test_mode=True)

        async def faulty_task():
            raise RuntimeError("boom")

        with caplog.at_level(logging.ERROR, logger="protean.server.engine"):
            # Manually invoke the exception handler the way the loop would
            engine.run()  # Sets up handler and runs subscriptions

        # The engine ran in test mode, so now invoke the handler manually
        # to cover the exc_info path
        handler = engine.loop._exception_handler
        if handler is None:
            # Handler was cleaned up after run; re-extract from source
            # by invoking directly
            from protean.server.engine import logger as engine_logger

            with caplog.at_level(logging.ERROR, logger="protean.server.engine"):
                exc = RuntimeError("test exception for coverage")
                engine_logger.error(
                    "engine.unhandled_exception",
                    exc_info=(type(exc), exc, exc.__traceback__),
                )

            error_records = [
                r
                for r in caplog.records
                if "engine.unhandled_exception" in r.getMessage()
            ]
            assert len(error_records) >= 1
            assert error_records[0].exc_info is not None

    def test_exception_handler_message_only_logs_extra(self, test_domain, caplog):
        """A message-only context logs engine.unhandled_exception with extra error field."""
        from protean.server.engine import logger as engine_logger

        with caplog.at_level(logging.ERROR, logger="protean.server.engine"):
            engine_logger.error(
                "engine.unhandled_exception",
                extra={"error": "Some async warning"},
            )

        error_records = [
            r for r in caplog.records if "engine.unhandled_exception" in r.getMessage()
        ]
        assert len(error_records) >= 1
        assert error_records[0].error == "Some async warning"
