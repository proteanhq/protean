import asyncio
import logging
from unittest.mock import MagicMock, patch

import pytest

from protean import Aggregate, Domain, Event, EventHandler
from protean.fields import Identifier, String
from protean.infra.database import Database
from protean.infra.registry import caches as cache_registry
from protean.infra.registry import databases as database_registry
from protean.port.broker import BrokerPort
from protean.port.database import DatabaseCapabilities
from protean.server.engine import Engine
from protean.utils.mixins import handle


class ShutdownUser(Aggregate):
    email: String()


class ShutdownUserRegistered(Event, part_of=ShutdownUser):
    user_id: Identifier()


class ShutdownUserHandler(EventHandler, part_of=ShutdownUser):
    @handle(ShutdownUserRegistered)
    def on_registered(self, event: ShutdownUserRegistered) -> None:
        pass


@pytest.mark.no_test_domain
class TestDomainClose:
    def test_close_is_idempotent(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        domain.close()
        domain.close()

    def test_close_continues_on_adapter_error(self, caplog):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with (
            patch.object(
                domain.event_store,
                "close",
                side_effect=RuntimeError("connection lost"),
            ),
            patch.object(domain.brokers, "close") as mock_broker_close,
            caplog.at_level(logging.ERROR),
        ):
            domain.close()

        mock_broker_close.assert_called_once()
        assert any("Error closing event store" in r.message for r in caplog.records)

    def test_close_order_is_reverse_of_init(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        call_order = []

        with (
            patch.object(
                domain.event_store,
                "close",
                side_effect=lambda: call_order.append("event_store"),
            ),
            patch.object(
                domain.brokers,
                "close",
                side_effect=lambda: call_order.append("brokers"),
            ),
            patch.object(
                domain.caches,
                "close",
                side_effect=lambda: call_order.append("caches"),
            ),
            patch.object(
                domain.databases,
                "close",
                side_effect=lambda: call_order.append("providers"),
            ),
        ):
            domain.close()

        assert call_order == ["event_store", "brokers", "caches", "providers"]


@pytest.mark.no_test_domain
class TestEngineShutdownOrder:
    def test_shutdown_closes_domain_once_after_subscriptions(self):
        domain = Domain(name="Test")
        domain.register(ShutdownUser)
        domain.register(ShutdownUserRegistered)
        domain.register(ShutdownUserHandler)
        domain.init(traverse=False)

        try:
            with domain.domain_context():
                engine = Engine(domain, test_mode=True)
                subscriptions = list(engine._subscriptions.values())
                assert subscriptions
                assert all(sub.keep_going for sub in subscriptions)

                still_running_at_close = []
                original_close = domain._close_adapters

                def tracked_close():
                    still_running_at_close.append(
                        [sub.keep_going for sub in subscriptions]
                    )
                    original_close()

                with patch.object(domain, "_close_adapters", side_effect=tracked_close):
                    engine.loop.run_until_complete(engine.shutdown())

                assert still_running_at_close == [[False] * len(subscriptions)]

        finally:
            domain.close()

    def test_shutdown_domain_close_error_does_not_prevent_loop_stop(self, caplog):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with domain.domain_context():
            engine = Engine(domain, test_mode=True)

            with (
                patch.object(
                    domain,
                    "_close_adapters",
                    side_effect=RuntimeError("cleanup failed"),
                ),
                caplog.at_level(logging.ERROR),
            ):
                engine.loop.run_until_complete(engine.shutdown())

            assert any("engine.cleanup_failed" in r.message for r in caplog.records)


# ``[server].drain_timeout`` sets how long shutdown waits before it force-cancels
# in-flight tasks.
class TestConfigurableDrainWindow:
    def _engine(self, drain_timeout=None):
        domain = Domain(name="Test")
        if drain_timeout is not None:
            domain.config["server"]["drain_timeout"] = drain_timeout
        domain.init(traverse=False)
        with domain.domain_context():
            return Engine(domain, test_mode=True)

    def _drain_with_inflight(self, engine, sleep_for):
        """Run shutdown while a handler sleeps, and return whether it completed or was cancelled."""
        state = {"completed": False, "cancelled": False}

        async def slow_handler():
            try:
                await asyncio.sleep(sleep_for)
                state["completed"] = True
            except asyncio.CancelledError:
                state["cancelled"] = True
                raise

        async def _run():
            task = asyncio.ensure_future(slow_handler())
            await engine.shutdown()
            return task

        engine.loop.run_until_complete(_run())
        return state

    @pytest.mark.parametrize("value, expected", [(None, 10.0), (3, 3.0)])
    def test_window_is_read_with_a_default_of_ten(self, value, expected):
        engine = self._engine(drain_timeout=value)
        assert engine.drain_timeout == expected

    def test_short_window_cancels_straggler(self, caplog):
        """A 0.05-second window cancels a 1-second in-flight handler and logs the cancel.

        Under the 10-second default the handler would finish, so only the
        configured window can cancel it.
        """
        engine = self._engine(drain_timeout=0.05)
        with caplog.at_level(logging.DEBUG):
            state = self._drain_with_inflight(engine, sleep_for=1.0)
        assert state["cancelled"] is True
        assert state["completed"] is False
        assert any("engine.cancelling_tasks" in r.message for r in caplog.records)

    def test_generous_window_lets_inflight_finish(self):
        engine = self._engine(drain_timeout=2.0)
        # A 0.05-second handler also finishes within the 10-second default. The
        # drain_timeout assertion checks that the configured window is in use.
        assert engine.drain_timeout == 2.0
        state = self._drain_with_inflight(engine, sleep_for=0.05)
        assert state["completed"] is True
        assert state["cancelled"] is False

    @pytest.mark.parametrize(
        "value",
        [
            "not-a-number",
            True,
            False,
            float("nan"),
            float("inf"),
            float("-inf"),
            "nan",
            "inf",
            10**400,
        ],
    )
    def test_invalid_window_falls_back_to_ten_and_warns(self, caplog, value):
        """An invalid value falls back to 10 seconds with a warning and no raise.

        The warning keeps a mistyped value from being ignored in silence.

        Bool subclasses int, so ``float()`` would turn a TOML
        ``drain_timeout = true`` into 1.0 and shrink the grace period. Both bools
        are invalid.

        NaN and infinity pass ``float()`` but give no usable window. Every
        comparison with NaN is false, so a NaN window passes the positive check
        and reaches ``asyncio.wait``. That call returns on the next loop step and
        force-cancels in-flight handlers with no grace. An infinite window never
        ends, so shutdown would never finish.

        An int beyond float range is too large for ``float()`` and is invalid too.
        """
        with caplog.at_level(logging.WARNING, logger="protean.server.engine"):
            engine = self._engine(drain_timeout=value)

        assert engine.drain_timeout == 10.0
        assert any(
            "drain_timeout_invalid_using_default" in r.message for r in caplog.records
        )

    @pytest.mark.parametrize("value", [0, -5])
    def test_non_positive_window_falls_back_to_ten_and_warns(self, caplog, value):
        """A zero or negative window falls back to 10 seconds with a warning.

        A zero window gives no grace, and a negative one is invalid. The warning
        tells the operator that the configured window was rejected.
        """
        with caplog.at_level(logging.WARNING, logger="protean.server.engine"):
            engine = self._engine(drain_timeout=value)

        assert engine.drain_timeout == 10.0
        assert any(
            "drain_timeout_not_positive_using_default" in r.message
            for r in caplog.records
        )

    def test_long_window_is_kept_without_a_kill_timeout_warning(self, caplog):
        """A window longer than 30 seconds is kept and logs no warning.

        The Supervisor sizes its kill budget from the window.
        """
        with caplog.at_level(logging.WARNING, logger="protean.server.engine"):
            engine = self._engine(drain_timeout=45)

        assert engine.drain_timeout == 45.0
        assert [r.message for r in caplog.records if r.levelno >= logging.WARNING] == []


@pytest.mark.no_test_domain
class TestBrokerClose:
    def test_broker_port_close_is_noop(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        broker = domain.brokers["default"]
        assert type(broker._adapter).close is BrokerPort.close
        assert broker._adapter.close() is None
        broker._close()


@pytest.mark.no_test_domain
class TestCacheClose:
    def test_cache_port_close_is_noop(self):
        domain = Domain(name="Test")
        domain.config["caches"] = {
            "default": {"provider": "memory"},
        }
        domain.init(traverse=False)

        cache = domain.caches["default"]
        # The memory cache inherits the default no-op close().
        cache._close()


@pytest.mark.no_test_domain
class TestBrokersReinitializeClosesExisting:
    def test_reinitialize_closes_old_brokers(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        mock_broker = MagicMock()
        domain.brokers._brokers = {"default": mock_broker}

        domain.brokers._initialize()

        mock_broker._close.assert_called_once()


@pytest.mark.no_test_domain
class TestCachesReinitializeClosesExisting:
    def test_reinitialize_closes_old_caches_before_building_new_ones(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        steps = []
        mock_cache = MagicMock()
        mock_cache._close.side_effect = lambda: steps.append("close")
        domain.caches._caches = {"default": mock_cache}
        build = cache_registry.get

        def get(provider):
            steps.append("build")
            return build(provider)

        with patch.object(cache_registry, "get", side_effect=get):
            domain.caches._initialize()

        assert steps[0] == "close"
        assert steps.count("close") == 1
        assert "build" in steps


@pytest.mark.no_test_domain
class TestProvidersReinitializeClosesExisting:
    def test_reinitialize_closes_old_providers_before_building_new_ones(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        steps = []
        mock_adapter = MagicMock(capabilities=DatabaseCapabilities(0), config={})
        mock_adapter.close.side_effect = lambda: steps.append("close")
        domain.databases.close()
        domain.databases._databases = {
            "default": Database(domain, "default", mock_adapter)
        }
        build = database_registry.get

        def get(provider):
            steps.append("build")
            return build(provider)

        with patch.object(database_registry, "get", side_effect=get):
            domain.databases._initialize()

        assert steps[0] == "close"
        assert steps.count("close") == 1
        assert "build" in steps


@pytest.mark.no_test_domain
class TestRegistryCloseErrorIsolation:
    @pytest.mark.parametrize(
        "registry, attribute, kind, close",
        [
            # Each registry holds services, which close through ``_close``.
            ("brokers", "_brokers", "broker", "_close"),
            ("caches", "_caches", "cache", "_close"),
        ],
    )
    def test_close_continues_on_error(self, caplog, registry, attribute, kind, close):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        failing = MagicMock()
        getattr(failing, close).side_effect = RuntimeError("connection lost")
        ok = MagicMock()
        adapters = getattr(domain, registry)
        setattr(adapters, attribute, {"failing": failing, "ok": ok})

        with caplog.at_level(logging.ERROR):
            adapters.close()

        getattr(failing, close).assert_called_once()
        getattr(ok, close).assert_called_once()
        assert any(
            f"Error closing {kind} 'failing'" in r.message for r in caplog.records
        )

    def test_database_close_continues_on_error(self, caplog):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        failing = MagicMock(capabilities=DatabaseCapabilities(0), config={})
        failing.close.side_effect = RuntimeError("connection lost")
        ok = MagicMock(capabilities=DatabaseCapabilities(0), config={})
        domain.databases.close()
        domain.databases._databases = {
            "failing": Database(domain, "failing", failing),
            "ok": Database(domain, "ok", ok),
        }

        with caplog.at_level(logging.ERROR):
            domain.databases.close()

        failing.close.assert_called_once()
        ok.close.assert_called_once()
        assert any(
            "Error closing provider 'failing'" in r.message for r in caplog.records
        )


@pytest.mark.no_test_domain
class TestEventStoreCloseWhenNone:
    def test_close_with_no_event_store(self):
        domain = Domain(name="Test")
        domain.event_store._adapter = None
        domain.event_store.close()


@pytest.mark.no_test_domain
class TestEngineShutdownTaskExceptionRetrieval:
    def test_shutdown_retrieves_task_exceptions(self, caplog):
        domain = Domain(name="Test")
        domain.init(traverse=False)

        with domain.domain_context():
            engine = Engine(domain, test_mode=True)

            task_started = asyncio.Event()

            async def failing_task():
                task_started.set()
                # The delay keeps the task in flight when shutdown collects
                # asyncio.all_tasks(). failing_task raises during the
                # asyncio.wait() grace period, and asyncio.wait() returns it in
                # the `done` set.
                await asyncio.sleep(0.1)
                raise ValueError("task error")

            async def run_shutdown_with_failing_task():
                # No reference is kept on purpose. Shutdown collects the task
                # through asyncio.all_tasks(), and the loop keeps it alive until then.
                asyncio.ensure_future(failing_task())  # noqa: RUF006
                await task_started.wait()
                await engine.shutdown()

            with caplog.at_level(logging.DEBUG):
                engine.loop.run_until_complete(run_shutdown_with_failing_task())

            assert any(
                "Task" in r.message and "raised during shutdown" in r.message
                for r in caplog.records
            )


@pytest.mark.no_test_domain
class TestRedisBrokerCloseEdgeCases:
    """The tests build the broker without a Redis server."""

    def test_close_when_already_none(self):
        from protean.adapters.broker.redis import RedisBroker

        broker = object.__new__(RedisBroker)
        broker.redis_instance = None
        broker.name = "test"
        broker.close()

    def test_close_exception_is_logged(self, caplog):
        from protean.adapters.broker.redis import RedisBroker

        broker = object.__new__(RedisBroker)
        broker.name = "test"
        mock_redis = MagicMock()
        mock_redis.close.side_effect = RuntimeError("connection error")
        broker.redis_instance = mock_redis

        with caplog.at_level(logging.ERROR):
            broker.close()

        assert any("Error closing Redis broker" in r.message for r in caplog.records)


@pytest.mark.no_test_domain
class TestRedisBrokerReconnectAfterClose:
    """A closed Redis connection reconnects on its next use.

    Engine shutdown calls ``close()``, which sets ``redis_instance`` to ``None``.
    Under CI timing, a late poll read or a test-teardown ``clear`` can still run
    after that. Each call reconnects, where a ``None`` client would raise
    ``AttributeError`` and stop the subscription poll loop. The tests use mocks
    and need no Redis server.
    """

    def _make_broker(self):
        from protean.adapters.broker.redis import RedisBroker

        broker = object.__new__(RedisBroker)
        broker.name = "test"
        broker.config = {"URI": "redis://localhost:6379/0"}
        broker._pool_kwargs = {}
        broker.redis_instance = None
        broker._consumer_name = "consumer-test"
        broker._created_groups_set = set()
        broker._group_creation_times = {}
        broker._published_streams = {}
        return broker

    def test_client_reuses_live_instance_without_reconnecting(self):
        broker = self._make_broker()
        broker.redis_instance = MagicMock()

        with patch("redis.Redis.from_url") as from_url:
            result = broker._client

        assert result is broker.redis_instance
        from_url.assert_not_called()

    def test_read_revives_closed_connection(self):
        broker = self._make_broker()
        # Pre-populate the group cache so create_group does not hit Redis.
        broker._created_groups_set = {"stream:group"}
        mock_client = MagicMock()
        mock_client.xreadgroup.return_value = []

        with patch("redis.Redis.from_url", return_value=mock_client):
            result = broker.read("stream", "group", 1)

        assert result == []
        assert broker.redis_instance is mock_client
        assert mock_client.xreadgroup.called

    def test_clear_revives_closed_connection(self):
        broker = self._make_broker()
        broker._created_groups_set = {"stream:group"}
        broker._group_creation_times = {"group": 1.0}
        mock_client = MagicMock()

        with patch("redis.Redis.from_url", return_value=mock_client):
            broker.clear()

        mock_client.flushdb.assert_called_once()
        assert broker.redis_instance is mock_client
        assert broker._created_groups_set == set()
        assert broker._group_creation_times == {}

    def test_publish_revives_closed_connection(self):
        broker = self._make_broker()
        mock_client = MagicMock()
        mock_client.xadd.return_value = b"1-0"

        with patch("redis.Redis.from_url", return_value=mock_client):
            identifier = broker.publish("stream", {"k": "v"})

        assert identifier == "1-0"
        assert broker.redis_instance is mock_client
        mock_client.xadd.assert_called_once()

    def test_read_blocking_reconnects_on_connection_error(self):
        """A dropped socket in ``read_blocking`` triggers a reconnect.

        ``read_blocking`` catches a "Connection closed by server" error on the
        blocking XREADGROUP and returns ``[]``, so the Broker service's retry never
        runs. The next poll tick reads from a healthy socket only when
        ``read_blocking`` reconnects itself.
        """
        import redis

        broker = self._make_broker()
        broker._created_groups_set = {"stream:group"}
        mock_client = MagicMock()
        mock_client.xreadgroup.side_effect = redis.ConnectionError(
            "Connection closed by server."
        )
        mock_client.ping.return_value = True
        broker.redis_instance = mock_client

        result = broker.read_blocking(
            "stream", "group", "consumer", timeout_ms=100, limit=1
        )

        assert result == []
        # The connection check pinged the client.
        mock_client.ping.assert_called_once()

    def test_read_blocking_does_not_reconnect_on_non_connection_error(self):
        broker = self._make_broker()
        broker._created_groups_set = {"stream:group"}
        mock_client = MagicMock()
        mock_client.xreadgroup.side_effect = ValueError("bad payload")
        broker.redis_instance = mock_client

        result = broker.read_blocking(
            "stream", "group", "consumer", timeout_ms=100, limit=1
        )

        assert result == []
        mock_client.ping.assert_not_called()


@pytest.mark.no_test_domain
class TestRedisCacheCloseEdgeCases:
    """The tests build the cache without a Redis server."""

    def test_close_when_already_none(self):
        from protean.adapters.cache.redis import RedisCache

        cache = object.__new__(RedisCache)
        cache.r = None
        cache.name = "test"
        cache.close()

    def test_close_exception_is_logged(self, caplog):
        from protean.adapters.cache.redis import RedisCache

        cache = object.__new__(RedisCache)
        cache.name = "test"
        mock_redis = MagicMock()
        mock_redis.close.side_effect = RuntimeError("connection error")
        cache.r = mock_redis

        with caplog.at_level(logging.ERROR):
            cache.close()

        assert any("Error closing Redis cache" in r.message for r in caplog.records)


class _RecordingComponent:
    def __init__(self, name: str, steps: list[str]) -> None:
        self.name = name
        self.steps = steps

    async def shutdown(self) -> None:
        self.steps.append(f"stop:{self.name}")


class _RecordingShutdownEngine(Engine):
    steps: list[str]

    async def _write_store_positions(self) -> None:
        self.steps.append("write_positions")
        await super()._write_store_positions()

    def _cleanup_signal_handlers(self) -> None:
        self.steps.append("cleanup_signals")
        super()._cleanup_signal_handlers()


@pytest.mark.no_test_domain
class TestEngineShutdownSequence:
    def test_shutdown_runs_each_step_in_order(self):
        domain = Domain(name="Test")
        domain.init(traverse=False)
        steps: list[str] = []

        with domain.domain_context():
            engine = _RecordingShutdownEngine(domain, test_mode=True)
            engine.steps = steps

            async def stop_health_server() -> None:
                steps.append("health_stop")

            engine._health_server.stop = stop_health_server
            engine._subscriptions = {"handler": _RecordingComponent("handler", steps)}
            engine._broker_subscriptions = {
                "subscriber": _RecordingComponent("subscriber", steps)
            }
            engine._outbox_processors = {"outbox": _RecordingComponent("outbox", steps)}
            engine._dlq_maintenance = _RecordingComponent("dlq", steps)

            original_loop_stop = engine.loop.stop

            def stop_loop() -> None:
                steps.append("loop_stop")
                original_loop_stop()

            engine.loop.stop = stop_loop

            async def straggler() -> None:
                try:
                    await asyncio.sleep(10)
                except asyncio.CancelledError:
                    steps.append("cancelled:straggler")
                    raise

            async def run() -> None:
                task = asyncio.ensure_future(straggler())
                await asyncio.sleep(0)
                engine.drain_timeout = 0.01
                await engine.shutdown()
                assert task.cancelled()

            with patch.object(
                domain,
                "_close_adapters",
                side_effect=lambda: steps.append("domain_close"),
            ):
                engine.loop.run_until_complete(run())

        assert steps == [
            "health_stop",
            "stop:handler",
            "stop:subscriber",
            "stop:outbox",
            "stop:dlq",
            "cancelled:straggler",
            "write_positions",
            "domain_close",
            "cleanup_signals",
            "loop_stop",
        ]
