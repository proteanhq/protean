"""The engine passes the ``priority_lanes`` settings to each outbox processor and stream subscription.

The tests use a mock engine, so they need no Redis or PostgreSQL.
"""

import asyncio
from unittest.mock import MagicMock

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.fields import Identifier, String
from protean.server.outbox_processor import OutboxProcessor
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils.mixins import handle


class Account(BaseAggregate):
    email: String()
    name: String()


class AccountRegistered(BaseEvent):
    id: Identifier()
    email: String()


class RegisterAccount(BaseCommand):
    email: String()
    name: String()


def _noop(*args, **kwargs):
    pass


class AccountEventHandler(BaseEventHandler):
    @handle(AccountRegistered)
    def handle_account_registered(self, event: AccountRegistered) -> None:
        _noop(event)


class AccountCommandHandler(BaseCommandHandler):
    @handle(RegisterAccount)
    def handle_register_account(self, command: RegisterAccount) -> None:
        _noop(command)


def _make_engine_mock(domain_config):
    """Return a mock engine with *domain_config* and the members the outbox processor and subscription read.

    A real ``Engine`` needs an event store and database providers.
    """
    engine = MagicMock()
    engine.domain.config = domain_config
    engine.domain.brokers = {"default": MagicMock()}
    engine.shutting_down = False
    engine.draining = False
    engine.emitter = MagicMock()
    engine.loop = asyncio.new_event_loop()
    return engine


class TestBackwardCompatibilityNoConfig:
    def test_stream_subscription_lanes_disabled_by_default(self):
        class _FakeHandler:
            __name__ = "FakeHandler"
            __module__ = "tests.priority"
            __qualname__ = "FakeHandler"

        engine = _make_engine_mock({"server": {}})
        sub = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=_FakeHandler,
        )

        assert sub._lanes_enabled is False
        # The ``poll()`` loop does not read the backfill stream while lanes are off.
        assert sub.backfill_stream == "orders:backfill"

    def test_outbox_processor_lanes_disabled_by_default(self):
        engine = _make_engine_mock({"server": {}})
        processor = OutboxProcessor(engine, "default", "default")

        assert processor._lanes_enabled is False
        assert processor._lane_threshold == 0
        assert processor._backfill_suffix == "backfill"


class TestLanesConfigFlowsToOutboxProcessor:
    def test_enabled_flag_propagates(self):
        engine = _make_engine_mock(
            {
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "threshold": 0,
                        "backfill_suffix": "backfill",
                    },
                },
            }
        )
        processor = OutboxProcessor(engine, "default", "default")

        assert processor._lanes_enabled is True

    def test_threshold_propagates(self):
        engine = _make_engine_mock(
            {
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "threshold": -25,
                        "backfill_suffix": "backfill",
                    },
                },
            }
        )
        processor = OutboxProcessor(engine, "default", "default")

        assert processor._lane_threshold == -25

    def test_backfill_suffix_propagates(self):
        engine = _make_engine_mock(
            {
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "threshold": 0,
                        "backfill_suffix": "migration",
                    },
                },
            }
        )
        processor = OutboxProcessor(engine, "default", "default")

        assert processor._backfill_suffix == "migration"

    def test_all_config_values_together(self):
        engine = _make_engine_mock(
            {
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "threshold": 10,
                        "backfill_suffix": "low-prio",
                    },
                },
            }
        )
        processor = OutboxProcessor(engine, "default", "default")

        assert processor._lanes_enabled is True
        assert processor._lane_threshold == 10
        assert processor._backfill_suffix == "low-prio"


class TestLanesConfigFlowsToStreamSubscription:
    class _FakeHandler:
        __name__ = "FakeHandler"
        __module__ = "tests.priority"
        __qualname__ = "FakeHandler"

    def test_enabled_flag_propagates(self):
        engine = _make_engine_mock(
            {
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "backfill_suffix": "backfill",
                    },
                },
            }
        )
        sub = StreamSubscription(
            engine=engine,
            stream_category="customer",
            handler=self._FakeHandler,
        )

        assert sub._lanes_enabled is True

    def test_backfill_stream_name_default_suffix(self):
        engine = _make_engine_mock(
            {
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "backfill_suffix": "backfill",
                    },
                },
            }
        )
        sub = StreamSubscription(
            engine=engine,
            stream_category="customer",
            handler=self._FakeHandler,
        )

        assert sub.backfill_stream == "customer:backfill"

    def test_backfill_stream_name_custom_suffix(self):
        engine = _make_engine_mock(
            {
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "backfill_suffix": "migration",
                    },
                },
            }
        )
        sub = StreamSubscription(
            engine=engine,
            stream_category="customer",
            handler=self._FakeHandler,
        )

        assert sub._backfill_suffix == "migration"
        assert sub.backfill_stream == "customer:migration"

    def test_all_config_values_together(self):
        engine = _make_engine_mock(
            {
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "backfill_suffix": "slow-lane",
                    },
                },
            }
        )
        sub = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=self._FakeHandler,
        )

        assert sub._lanes_enabled is True
        assert sub._backfill_suffix == "slow-lane"
        assert sub.backfill_stream == "orders:slow-lane"
        assert sub.backfill_dlq_stream == "orders:slow-lane:dlq"

    def test_disabled_lanes_still_computes_backfill_stream(self):
        engine = _make_engine_mock(
            {
                "server": {
                    "priority_lanes": {
                        "enabled": False,
                        "backfill_suffix": "backfill",
                    },
                },
            }
        )
        sub = StreamSubscription(
            engine=engine,
            stream_category="orders",
            handler=self._FakeHandler,
        )

        assert sub._lanes_enabled is False
        # The ``poll()`` loop does not read the backfill stream while lanes are off.
        assert sub.backfill_stream == "orders:backfill"


class TestEnginePriorityRestoration:
    @pytest.mark.asyncio
    async def test_handle_message_sets_priority_context(self):
        from protean.server.engine import Engine
        from protean.utils.eventing import (
            DomainMeta,
            Message,
            MessageHeaders,
            Metadata,
        )
        from protean.utils.processing import current_priority

        captured_priority = []

        class _PriorityCapturingHandler:
            __name__ = "PriorityCapturingHandler"
            __module__ = "tests.priority"
            __qualname__ = "PriorityCapturingHandler"
            element_type = None

            @classmethod
            def _handle(cls, message):
                captured_priority.append(current_priority())

            @classmethod
            def handle_error(cls, exc, message):
                pass

        headers = MessageHeaders(id="test-1", type="TestEvent", stream="test")
        domain_meta = DomainMeta(
            kind="COMMAND",
            stream_category="test",
            priority=-50,
        )
        metadata = Metadata(headers=headers, domain=domain_meta)
        message = Message(data={"test": True}, metadata=metadata)

        engine = MagicMock()
        engine.shutting_down = False
        engine.draining = False
        engine.emitter = MagicMock()

        # ``handle_message`` runs inside a domain context, so the test builds a real domain.
        from protean.domain import Domain

        domain = Domain(name="TestPriorityEngine")
        engine.domain = domain

        with domain.domain_context():
            result = await Engine.handle_message(
                engine, _PriorityCapturingHandler, message
            )

        assert result is True
        assert len(captured_priority) == 1
        assert captured_priority[0] == -50

    @pytest.mark.asyncio
    async def test_handle_message_default_priority_when_no_domain_meta(self):
        from protean.server.engine import Engine
        from protean.utils.eventing import (
            Message,
            MessageHeaders,
            Metadata,
        )
        from protean.utils.processing import current_priority

        captured_priority = []

        class _PriorityCapturingHandler:
            __name__ = "DefaultPriorityHandler"
            __module__ = "tests.priority"
            __qualname__ = "DefaultPriorityHandler"
            element_type = None

            @classmethod
            def _handle(cls, message):
                captured_priority.append(current_priority())

            @classmethod
            def handle_error(cls, exc, message):
                pass

        headers = MessageHeaders(id="test-2", type="TestEvent", stream="test")
        metadata = Metadata(headers=headers, domain=None)
        message = Message(data={"test": True}, metadata=metadata)

        engine = MagicMock()
        engine.shutting_down = False
        engine.draining = False
        engine.emitter = MagicMock()

        from protean.domain import Domain

        domain = Domain(name="TestPriorityEngineDefault")
        engine.domain = domain

        with domain.domain_context():
            result = await Engine.handle_message(
                engine, _PriorityCapturingHandler, message
            )

        assert result is True
        assert len(captured_priority) == 1
        assert captured_priority[0] == 0


class TestPriorityLanesConfigValidation:
    def test_invalid_enabled_type_raises(self):
        from protean.domain import Domain
        from protean.exceptions import ConfigurationError

        domain = Domain(
            name="TestBadEnabled",
            config={
                "server": {
                    "priority_lanes": {
                        "enabled": "yes",
                    },
                },
            },
        )

        with pytest.raises(ConfigurationError, match="must be a bool"):
            domain.init(traverse=False)

    def test_invalid_threshold_type_raises(self):
        from protean.domain import Domain
        from protean.exceptions import ConfigurationError

        domain = Domain(
            name="TestBadThreshold",
            config={
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "threshold": "abc",
                    },
                },
            },
        )

        with pytest.raises(ConfigurationError, match="must be an integer"):
            domain.init(traverse=False)

    def test_bool_threshold_raises(self):
        from protean.domain import Domain
        from protean.exceptions import ConfigurationError

        domain = Domain(
            name="TestBoolThreshold",
            config={
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        # ``bool`` is a subclass of ``int``, so a check with ``isinstance(value, int)`` alone would accept ``True``.
                        "threshold": True,
                    },
                },
            },
        )

        with pytest.raises(ConfigurationError, match="must be an integer"):
            domain.init(traverse=False)

    def test_empty_backfill_suffix_raises(self):
        from protean.domain import Domain
        from protean.exceptions import ConfigurationError

        domain = Domain(
            name="TestEmptySuffix",
            config={
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "backfill_suffix": "",
                    },
                },
            },
        )

        with pytest.raises(ConfigurationError, match="non-empty string"):
            domain.init(traverse=False)

    def test_whitespace_only_backfill_suffix_raises(self):
        from protean.domain import Domain
        from protean.exceptions import ConfigurationError

        domain = Domain(
            name="TestWhitespaceSuffix",
            config={
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "backfill_suffix": "   ",
                    },
                },
            },
        )

        with pytest.raises(ConfigurationError, match="non-empty string"):
            domain.init(traverse=False)

    def test_valid_config_does_not_raise(self):
        from protean.domain import Domain

        domain = Domain(
            name="TestValidConfig",
            config={
                "server": {
                    "priority_lanes": {
                        "enabled": True,
                        "threshold": -25,
                        "backfill_suffix": "migration",
                    },
                },
            },
        )

        domain.init(traverse=False)
