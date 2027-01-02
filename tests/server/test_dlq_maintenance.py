import asyncio
import contextlib
import logging
from datetime import UTC, datetime, timedelta

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Subscriber,
    handle,
)
from protean.exceptions import ConfigurationError
from protean.port.broker import BrokerCapabilities
from protean.server.dlq_maintenance import (
    DLQMaintenanceTask,
    _resolve_callback,
    _retention_cutoff,
)
from protean.server.engine import Engine
from protean.server.subscription.partitioned_stream_subscription import (
    PartitionedStreamSubscription,
)
from protean.server.subscription.profiles import (
    SubscriptionConfig,
    SubscriptionProfile,
)
from protean.utils.dlq import discover_subscriptions
from protean.utils.telemetry import get_domain_metrics

_LOGGER = "protean.server.dlq_maintenance"


class DLQMaintAggregate(Aggregate):
    name: str


class DLQMaintEvent(Event, part_of=DLQMaintAggregate):
    name: str


class DLQMaintHandler(EventHandler, part_of=DLQMaintAggregate):
    pass


class DLQMaintOtherHandler(EventHandler, part_of=DLQMaintAggregate):
    pass


class DLQMaintFeed(Subscriber, stream="partner-feed", broker="default"):
    def __call__(self, data: dict) -> None:
        pass


class DLQMaintPartnerFeed(Subscriber, stream="partner-feed", broker="external"):
    def __call__(self, data: dict) -> None:
        pass


class DLQMaintSameNameFeed(
    Subscriber, stream="dlqtwobrokers::dlq_maint_aggregate", broker="external"
):
    def __call__(self, data: dict) -> None:
        pass


class FakeBroker:
    def __init__(
        self, capabilities: BrokerCapabilities = BrokerCapabilities.DEAD_LETTER_QUEUE
    ) -> None:
        self._capabilities = capabilities
        self._trim_calls: list[tuple[str, datetime]] = []
        self._depths: dict[str, int] = {}
        self._trim_returns: dict[str, int] = {}

    @property
    def capabilities(self) -> BrokerCapabilities:
        return self._capabilities

    def dlq_trim(self, dlq_stream: str, older_than: datetime) -> int:
        self._trim_calls.append((dlq_stream, older_than))
        return self._trim_returns.get(dlq_stream, 0)

    def dlq_depth(self, dlq_stream: str) -> int:
        return self._depths.get(dlq_stream, 0)


class FakeSubscription:
    """A fake subscription that carries DLQ overrides on ``config``."""

    def __init__(
        self,
        dlq_stream: str,
        dlq_retention_hours: int | None = None,
        dlq_alert_threshold: int | None = None,
    ) -> None:
        self.dlq_stream = dlq_stream
        self.config = SubscriptionConfig(
            dlq_retention_hours=dlq_retention_hours,
            dlq_alert_threshold=dlq_alert_threshold,
        )


def _setup_domain(dlq_config: dict | None = None):
    domain = Domain(__file__, "DLQTest")
    domain.config["brokers"] = {"default": {"provider": "inline"}}
    if dlq_config is not None:
        domain.config["server"]["dlq"] = dlq_config
    return domain


def _register_handler(domain) -> None:
    domain.register(DLQMaintAggregate)
    domain.register(DLQMaintEvent)
    domain.register(DLQMaintHandler)
    domain.init(traverse=False)


def _dlq_config(alert_threshold: int = 1000) -> dict:
    return {
        "retention_hours": 168,
        "alert_threshold": alert_threshold,
        "alert_callback": None,
        "check_interval_seconds": 60,
    }


def _get_dlq_stream(domain) -> str:
    subs = discover_subscriptions(domain)
    assert len(subs) > 0, "Expected at least one subscription"
    return subs[0].dlq_stream


def _messages(caplog, message: str) -> list[logging.LogRecord]:
    return [r for r in caplog.records if r.getMessage() == message]


class TestRetentionCutoff:
    def test_cutoff_is_retention_hours_before_now_in_utc(self):
        before = datetime.now(UTC)
        cutoff = _retention_cutoff(24)
        after = datetime.now(UTC)

        assert cutoff.utcoffset() == timedelta(0)
        assert before - timedelta(hours=24) <= cutoff <= after - timedelta(hours=24)

    def test_cutoff_accepts_fractional_hours(self):
        before = datetime.now(UTC)
        cutoff = _retention_cutoff(0.5)

        assert cutoff <= before - timedelta(minutes=30) + timedelta(seconds=5)
        assert cutoff >= before - timedelta(minutes=30) - timedelta(seconds=5)


class TestResolveCallback:
    @pytest.mark.parametrize(
        "path",
        [
            None,
            "",
            "no_such_module.func",
            "os.path.no_such_attr_xyz",
            "justafunc",
            # os.path.sep resolves to a string, which is not callable.
            "os.path.sep",
        ],
        ids=[
            "none",
            "empty",
            "invalid_module",
            "invalid_attr",
            "no_dot",
            "non_callable",
        ],
    )
    def test_unusable_path_returns_none(self, path):
        assert _resolve_callback(path) is None


class TestDLQMaintenanceTaskInit:
    @pytest.mark.no_test_domain
    def test_reads_global_config(self):
        domain = _setup_domain(
            {
                "retention_hours": 48,
                "alert_threshold": 50,
                "alert_callback": None,
                "check_interval_seconds": 30,
            }
        )

        try:
            with domain.domain_context():
                domain.init(traverse=False)

                task = DLQMaintenanceTask(Engine(domain, test_mode=True))

                assert task.retention_hours == 48
                assert task.alert_threshold == 50
                assert task.check_interval == 30
                assert task.alert_callback is None
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_per_subscription_overrides(self):
        domain = _setup_domain()
        try:
            with domain.domain_context():
                domain.init(traverse=False)

                engine = Engine(domain, test_mode=True)
                engine._subscriptions = {
                    "order-handler": FakeSubscription(
                        "order:dlq",
                        dlq_retention_hours=24,
                        dlq_alert_threshold=10,
                    )
                }

                task = DLQMaintenanceTask(engine)

                assert task._per_sub_retention[("order:dlq", "default")] == 24
                assert task._per_sub_threshold[("order:dlq", "default")] == 10
        finally:
            domain.close()


class TestDLQMaintenanceCycle:
    @pytest.mark.no_test_domain
    @pytest.mark.asyncio
    async def test_trims_old_messages(self):
        domain = _setup_domain(_dlq_config())

        try:
            with domain.domain_context():
                _register_handler(domain)

                dlq_stream = _get_dlq_stream(domain)
                fake_broker = FakeBroker()
                fake_broker._trim_returns[dlq_stream] = 5

                engine = Engine(domain, test_mode=True)
                domain.brokers._brokers = {"default": fake_broker}

                task = DLQMaintenanceTask(engine)
                await task._maintenance_cycle()

                trimmed_streams = [call[0] for call in fake_broker._trim_calls]
                assert dlq_stream in trimmed_streams

                metrics = get_domain_metrics(domain)
                assert hasattr(metrics, "dlq_trimmed")
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    @pytest.mark.asyncio
    async def test_per_profile_override_honored(self):
        domain = _setup_domain(_dlq_config())

        try:
            with domain.domain_context():
                _register_handler(domain)

                dlq_stream = _get_dlq_stream(domain)
                fake_broker = FakeBroker()
                fake_broker._trim_returns[dlq_stream] = 3

                engine = Engine(domain, test_mode=True)
                engine._subscriptions = {
                    "handler": FakeSubscription(dlq_stream, dlq_retention_hours=24)
                }
                domain.brokers._brokers = {"default": fake_broker}

                task = DLQMaintenanceTask(engine)
                await task._maintenance_cycle()

                assert len(fake_broker._trim_calls) > 0, "Expected trim to be called"
                _stream, older_than = fake_broker._trim_calls[0]
                expected = datetime.now(UTC) - timedelta(hours=24)
                assert abs(older_than - expected) < timedelta(seconds=2)
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "depth, threshold, alerts",
        [(10, 5, True), (5, 5, True), (4, 5, False)],
        ids=["above_threshold", "at_threshold", "below_threshold"],
    )
    async def test_alert_fires_only_when_threshold_reached(
        self, caplog, depth, threshold, alerts
    ):
        domain = _setup_domain(_dlq_config(alert_threshold=threshold))

        try:
            with domain.domain_context():
                _register_handler(domain)

                dlq_stream = _get_dlq_stream(domain)
                fake_broker = FakeBroker()
                fake_broker._depths[dlq_stream] = depth

                engine = Engine(domain, test_mode=True)
                domain.brokers._brokers = {"default": fake_broker}

                task = DLQMaintenanceTask(engine)

                with caplog.at_level(logging.WARNING, logger=_LOGGER):
                    await task._maintenance_cycle()
        finally:
            domain.close()

        warnings = _messages(caplog, "dlq_maintenance.threshold_exceeded")
        assert bool(warnings) is alerts

    @pytest.mark.no_test_domain
    @pytest.mark.asyncio
    async def test_alert_callback_invoked(self):
        callback_calls: list[dict] = []

        def my_callback(**kwargs):
            callback_calls.append(kwargs)

        domain = _setup_domain(_dlq_config(alert_threshold=5))

        try:
            with domain.domain_context():
                _register_handler(domain)

                dlq_stream = _get_dlq_stream(domain)
                fake_broker = FakeBroker()
                fake_broker._depths[dlq_stream] = 20

                engine = Engine(domain, test_mode=True)
                domain.brokers._brokers = {"default": fake_broker}

                task = DLQMaintenanceTask(engine)
                task.alert_callback = my_callback
                await task._maintenance_cycle()

                assert len(callback_calls) > 0, "Callback should have been called"
                call = callback_calls[0]
                assert call["dlq_stream"] == dlq_stream
                assert call["depth"] == 20
                assert call["threshold"] == 5
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    @pytest.mark.asyncio
    async def test_callback_exception_does_not_crash(self, caplog):
        def bad_callback(**kwargs):
            raise RuntimeError("callback exploded")

        domain = _setup_domain(_dlq_config(alert_threshold=1))

        try:
            with domain.domain_context():
                _register_handler(domain)

                dlq_stream = _get_dlq_stream(domain)
                fake_broker = FakeBroker()
                fake_broker._depths[dlq_stream] = 10

                engine = Engine(domain, test_mode=True)
                domain.brokers._brokers = {"default": fake_broker}

                task = DLQMaintenanceTask(engine)
                task.alert_callback = bad_callback
                with caplog.at_level(logging.ERROR, logger=_LOGGER):
                    await task._maintenance_cycle()
        finally:
            domain.close()

        assert len(_messages(caplog, "dlq_maintenance.callback_failed")) == 1

    @pytest.mark.no_test_domain
    @pytest.mark.asyncio
    async def test_no_dlq_broker_skips_cycle(self):
        domain = _setup_domain()

        try:
            with domain.domain_context():
                _register_handler(domain)

                no_dlq_broker = FakeBroker(BrokerCapabilities.RELIABLE_MESSAGING)
                engine = Engine(domain, test_mode=True)
                domain.brokers._brokers = {"default": no_dlq_broker}

                task = DLQMaintenanceTask(engine)
                await task._maintenance_cycle()

                assert no_dlq_broker._trim_calls == []
        finally:
            domain.close()


class TestDLQMaintenanceCollectStreams:
    @pytest.mark.no_test_domain
    def test_deduplicates_streams(self):
        domain = _setup_domain()
        try:
            with domain.domain_context():
                _register_handler(domain)
                domain.register(DLQMaintOtherHandler)

                assert len(discover_subscriptions(domain)) == 2

                task = DLQMaintenanceTask(Engine(domain, test_mode=True))

                assert task._dlq_stream_brokers == [
                    (_get_dlq_stream(domain), "default")
                ]
        finally:
            domain.close()


class TestDLQMaintenanceStartAndRun:
    @pytest.mark.no_test_domain
    @pytest.mark.asyncio
    async def test_start_creates_named_task(self):
        domain = _setup_domain()
        try:
            with domain.domain_context():
                domain.init(traverse=False)

                engine = Engine(domain, test_mode=True)
                # The engine runs its own loop in production. The test swaps in the
                # running loop. ``asyncio.all_tasks()`` then lists the new task.
                engine.loop.close()
                engine.loop = asyncio.get_running_loop()

                task = DLQMaintenanceTask(engine)
                await task.start()

                running_tasks = [
                    t
                    for t in asyncio.all_tasks()
                    if "dlq-maintenance" in (t.get_name() or "")
                ]
                assert len(running_tasks) > 0

                task.keep_going = False
                for t in running_tasks:
                    t.cancel()
                    with contextlib.suppress(asyncio.CancelledError):
                        await t
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    @pytest.mark.asyncio
    async def test_run_survives_a_failed_cycle_and_stops_on_shutdown(self, caplog):
        domain = _setup_domain()
        try:
            with domain.domain_context():
                _register_handler(domain)

                engine = Engine(domain, test_mode=True)
                cycles = 0

                class _FirstCycleFails(DLQMaintenanceTask):
                    async def _maintenance_cycle(self) -> None:
                        nonlocal cycles
                        cycles += 1
                        if cycles == 1:
                            raise ConnectionError("connection dropped")
                        engine.shutting_down = True

                task = _FirstCycleFails(engine)
                task.check_interval = 0

                with caplog.at_level(logging.ERROR, logger=_LOGGER):
                    await task._run()
        finally:
            domain.close()

        assert cycles == 2
        assert len(_messages(caplog, "dlq_maintenance.cycle_failed")) == 1


class TestTheInlineBrokerTrimsByRetention:
    @pytest.mark.no_test_domain
    @pytest.mark.asyncio
    async def test_a_cycle_removes_the_entries_past_retention(self):
        # An inline DLQ stream has no Redis stream IDs, so the trim compares each
        # entry's ``failed_at`` with the cutoff.
        domain = _setup_domain(_dlq_config())

        try:
            with domain.domain_context():
                _register_handler(domain)
                dlq_stream = _get_dlq_stream(domain)
                broker = domain.brokers["default"]
                now = datetime.now(UTC)
                for name, age in [
                    ("expired", timedelta(hours=200)),
                    ("kept", timedelta(hours=1)),
                ]:
                    broker.publish(
                        dlq_stream,
                        {
                            "name": name,
                            "_dlq_metadata": {"failed_at": (now - age).isoformat()},
                        },
                    )

                task = DLQMaintenanceTask(Engine(domain, test_mode=True))
                await task._maintenance_cycle()

                [entry] = broker.dlq_list([dlq_stream])
                assert entry.payload["name"] == "kept"
        finally:
            domain.close()


@pytest.fixture
def two_broker_domain(request):
    """Yield a domain with an event handler, and a subscriber on the ``external`` broker.

    The parameter gives the order of the brokers in the config.
    """
    order = getattr(request, "param", ("default", "external"))
    domain = Domain(name="DLQTwoBrokers")
    domain.config["brokers"] = {name: {"provider": "inline"} for name in order}
    domain.config["server"]["dlq"] = _dlq_config(alert_threshold=1)
    with domain.domain_context():
        domain.register(DLQMaintPartnerFeed)
        _register_handler(domain)
        yield domain
    domain.close()


def _publish_failed(broker, dlq_stream: str, hours_ago: int) -> None:
    failed_at = datetime.now(UTC) - timedelta(hours=hours_ago)
    broker.publish(dlq_stream, {"_dlq_metadata": {"failed_at": failed_at.isoformat()}})


def _task_with_recorded_alerts(
    domain, subscription: FakeSubscription | None = None
) -> tuple[DLQMaintenanceTask, list[dict]]:
    engine = Engine(domain, test_mode=True)
    if subscription is not None:
        engine._subscriptions["fake"] = subscription
    alerts: list[dict] = []
    task = DLQMaintenanceTask(engine)
    task.alert_callback = lambda **kwargs: alerts.append(kwargs)
    return task, alerts


async def _run_cycle_with_external_first(
    domain, external: FakeBroker, monkeypatch, caplog
) -> FakeBroker:
    """Run a cycle that reaches the ``external`` stream first.

    Returns the fake ``default`` broker, which shows whether the cycle went on.
    """
    default = FakeBroker()
    task, _ = _task_with_recorded_alerts(domain)
    task._dlq_stream_brokers.sort(key=lambda pair: pair[1] == "default")
    monkeypatch.setattr(
        domain.brokers, "_brokers", {"default": default, "external": external}
    )
    with caplog.at_level(logging.ERROR, logger=_LOGGER):
        await task._maintenance_cycle()
    return default


@pytest.mark.no_test_domain
class TestEachDLQStreamIsMaintainedOnItsBroker:
    @pytest.mark.parametrize(
        "two_broker_domain",
        [("default", "external"), ("external", "default")],
        ids=["default_first", "external_first"],
        indirect=True,
    )
    @pytest.mark.asyncio
    async def test_a_cycle_trims_the_streams_of_both_brokers(self, two_broker_domain):
        default = two_broker_domain.brokers["default"]
        external = two_broker_domain.brokers["external"]
        handler_dlq = _get_dlq_stream(two_broker_domain)
        _publish_failed(default, handler_dlq, hours_ago=200)
        _publish_failed(external, "partner-feed:dlq", hours_ago=200)
        assert default.dlq_depth(handler_dlq) == 1
        assert external.dlq_depth("partner-feed:dlq") == 1

        task, _ = _task_with_recorded_alerts(two_broker_domain)
        await task._maintenance_cycle()

        assert default.dlq_list([handler_dlq]) == []
        assert external.dlq_list(["partner-feed:dlq"]) == []

    @pytest.mark.asyncio
    async def test_a_named_broker_stream_raises_a_depth_alert(self, two_broker_domain):
        external = two_broker_domain.brokers["external"]
        _publish_failed(external, "partner-feed:dlq", hours_ago=1)

        task, alerts = _task_with_recorded_alerts(two_broker_domain)
        await task._maintenance_cycle()

        assert alerts == [
            {"dlq_stream": "partner-feed:dlq", "depth": 1, "threshold": 1}
        ]

    @pytest.mark.asyncio
    async def test_a_same_named_stream_the_domain_does_not_write_is_kept(
        self, two_broker_domain
    ):
        default = two_broker_domain.brokers["default"]
        _publish_failed(default, "partner-feed:dlq", hours_ago=200)

        task, alerts = _task_with_recorded_alerts(two_broker_domain)
        await task._maintenance_cycle()

        assert len(default.dlq_list(["partner-feed:dlq"])) == 1
        assert alerts == []

    @pytest.mark.asyncio
    async def test_a_backfill_dlq_is_trimmed_on_the_default_broker(
        self, two_broker_domain
    ):
        two_broker_domain.config["server"]["priority_lanes"]["enabled"] = True
        [info] = [
            info
            for info in discover_subscriptions(two_broker_domain)
            if info.backfill_dlq_stream
        ]
        default = two_broker_domain.brokers["default"]
        _publish_failed(default, info.backfill_dlq_stream, hours_ago=200)
        assert default.dlq_depth(info.backfill_dlq_stream) == 1

        task, _ = _task_with_recorded_alerts(two_broker_domain)
        await task._maintenance_cycle()

        assert default.dlq_list([info.backfill_dlq_stream]) == []

    @pytest.mark.asyncio
    async def test_an_override_leaves_a_same_named_stream_on_another_broker_alone(
        self, two_broker_domain
    ):
        two_broker_domain.register(DLQMaintSameNameFeed)
        default = two_broker_domain.brokers["default"]
        external = two_broker_domain.brokers["external"]
        dlq_stream = _get_dlq_stream(two_broker_domain)
        assert dlq_stream == f"{DLQMaintSameNameFeed.meta_.stream}:dlq"
        _publish_failed(default, dlq_stream, hours_ago=48)
        _publish_failed(default, dlq_stream, hours_ago=1)
        _publish_failed(external, dlq_stream, hours_ago=48)

        task, alerts = _task_with_recorded_alerts(
            two_broker_domain,
            FakeSubscription(
                dlq_stream, dlq_retention_hours=24, dlq_alert_threshold=10
            ),
        )
        await task._maintenance_cycle()

        assert len(default.dlq_list([dlq_stream])) == 1
        assert len(external.dlq_list([dlq_stream])) == 1
        # The one alert is for ``external``, on the domain's own threshold.
        assert alerts == [{"dlq_stream": dlq_stream, "depth": 1, "threshold": 1}]

    @pytest.mark.asyncio
    async def test_a_broker_without_dlq_support_is_skipped(
        self, two_broker_domain, monkeypatch, caplog
    ):
        external = FakeBroker(BrokerCapabilities.RELIABLE_MESSAGING)

        default = await _run_cycle_with_external_first(
            two_broker_domain, external, monkeypatch, caplog
        )

        assert external._trim_calls == []
        assert [stream for stream, _ in default._trim_calls] == [
            _get_dlq_stream(two_broker_domain)
        ]
        assert caplog.records == []

    @pytest.mark.asyncio
    async def test_a_failing_broker_does_not_stop_the_others(
        self, two_broker_domain, monkeypatch, caplog
    ):
        class DownBroker(FakeBroker):
            @property
            def capabilities(self) -> BrokerCapabilities:
                raise ConnectionError("broker down")

        default = await _run_cycle_with_external_first(
            two_broker_domain, DownBroker(), monkeypatch, caplog
        )

        assert [stream for stream, _ in default._trim_calls] == [
            _get_dlq_stream(two_broker_domain)
        ]
        [failure] = _messages(caplog, "dlq_maintenance.stream_maintenance_failed")
        assert failure.dlq_stream == "partner-feed:dlq"


class DLQMaintLedger(Aggregate):
    name: str


class DLQMaintLedgerHandler(EventHandler, part_of=DLQMaintLedger):
    pass


class DLQMaintConfiguredHandler(
    EventHandler,
    part_of=DLQMaintAggregate,
    subscription_config={"dlq_retention_hours": 24, "dlq_alert_threshold": 5},
):
    pass


class DLQMaintCommand(Command, part_of=DLQMaintAggregate):
    name: str | None = None


class DLQMaintConfiguredCommandHandler(
    CommandHandler,
    part_of=DLQMaintAggregate,
    subscription_config={"dlq_retention_hours": 24, "dlq_alert_threshold": 5},
):
    @handle(DLQMaintCommand)
    def on_command(self, command: DLQMaintCommand) -> None:
        pass


@pytest.fixture
def stream_domain():
    """Yield a domain whose handlers get stream subscriptions on an inline broker."""
    domain = Domain(name="DLQOverrides")
    domain.config["brokers"] = {"default": {"provider": "inline"}}
    domain.config["server"]["default_subscription_type"] = "stream"
    domain.config["outbox"]["enabled"] = True
    domain.config["server"]["dlq"] = _dlq_config(alert_threshold=100)
    domain.register(DLQMaintAggregate)
    domain.register(DLQMaintLedger)
    domain.register(DLQMaintLedgerHandler)
    with domain.domain_context():
        yield domain
    domain.close()


@pytest.mark.no_test_domain
class TestAHandlerOverridesTheDLQDefaults:
    """A handler's overrides apply to its own DLQ stream (#2952)."""

    @pytest.mark.parametrize(
        ("handler", "sections", "stream_suffix"),
        [
            (
                DLQMaintHandler,
                {
                    "DLQMaintHandler": {
                        "dlq_retention_hours": 24,
                        "dlq_alert_threshold": 5,
                    }
                },
                "",
            ),
            (DLQMaintConfiguredHandler, {}, ""),
            (DLQMaintConfiguredCommandHandler, {}, ":command"),
        ],
        ids=["domain_toml", "subscription_config", "command_handler"],
    )
    @pytest.mark.asyncio
    async def test_the_engine_applies_the_override_to_that_stream_only(
        self, stream_domain, handler, sections, stream_suffix
    ):
        stream_domain.config["server"]["subscriptions"] = sections
        stream_domain.register(DLQMaintCommand)
        stream_domain.register(handler)
        stream_domain.init(traverse=False)
        broker = stream_domain.brokers["default"]
        category = DLQMaintAggregate.meta_.stream_category
        overridden = f"{category}{stream_suffix}:dlq"
        other = f"{DLQMaintLedger.meta_.stream_category}:dlq"
        for dlq_stream in (overridden, other):
            _publish_failed(broker, dlq_stream, hours_ago=48)
            for _ in range(5):
                _publish_failed(broker, dlq_stream, hours_ago=1)

        task, alerts = _task_with_recorded_alerts(stream_domain)
        await task._maintenance_cycle()

        assert broker.dlq_depth(overridden) == 5
        assert broker.dlq_depth(other) == 6
        assert alerts == [{"dlq_stream": overridden, "depth": 5, "threshold": 5}]

    def test_a_partitioned_subscription_carries_its_config(self, stream_domain):
        stream_domain.init(traverse=False)
        config = SubscriptionConfig(dlq_retention_hours=24)

        subscription = PartitionedStreamSubscription.from_partitioned_config(
            engine=Engine(stream_domain, test_mode=True),
            stream_category="orders",
            handler=DLQMaintHandler,
            config=config,
        )

        assert subscription.config is config


class TestSubscriptionConfigDLQOverrides:
    def test_from_profile_defaults_none(self):
        config = SubscriptionConfig.from_profile(SubscriptionProfile.PRODUCTION)
        assert config.dlq_retention_hours is None
        assert config.dlq_alert_threshold is None

    def test_from_dict_with_dlq_overrides(self):
        config = SubscriptionConfig.from_dict(
            {
                "dlq_retention_hours": 48,
                "dlq_alert_threshold": 25,
            }
        )
        assert config.dlq_retention_hours == 48
        assert config.dlq_alert_threshold == 25

    @pytest.mark.parametrize(
        "kwargs, message",
        [
            ({"dlq_retention_hours": -1}, "dlq_retention_hours must be positive"),
            ({"dlq_alert_threshold": 0}, "dlq_alert_threshold must be positive"),
            ({"dlq_retention_hours": "24"}, "dlq_retention_hours must be an integer"),
            ({"dlq_retention_hours": True}, "dlq_retention_hours must be an integer"),
            ({"dlq_alert_threshold": 1.5}, "dlq_alert_threshold must be an integer"),
        ],
        ids=[
            "negative_retention",
            "zero_threshold",
            "string",
            "bool",
            "float",
        ],
    )
    def test_validation_rejects_a_value_that_is_not_a_positive_integer(
        self, kwargs, message
    ):
        with pytest.raises(ConfigurationError, match=message):
            SubscriptionConfig(**kwargs)

    def test_from_profile_passes_dlq_overrides_into_to_dict(self):
        config = SubscriptionConfig.from_profile(
            SubscriptionProfile.PRODUCTION,
            dlq_retention_hours=72,
            dlq_alert_threshold=200,
        )
        assert config.dlq_retention_hours == 72
        assert config.dlq_alert_threshold == 200
        d = config.to_dict()
        assert d["dlq_retention_hours"] == 72
        assert d["dlq_alert_threshold"] == 200


class TestEngineDLQMaintenanceIntegration:
    @pytest.mark.no_test_domain
    def test_engine_creates_dlq_maintenance_when_enabled(self):
        domain = _setup_domain()
        domain.config["server"]["dlq"]["enabled"] = True
        try:
            with domain.domain_context():
                _register_handler(domain)

                engine = Engine(domain, test_mode=True)
                assert engine._dlq_maintenance is not None
                assert engine._dlq_maintenance.subscriber_name == "dlq-maintenance"
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_engine_skips_dlq_maintenance_when_disabled(self):
        # DLQ maintenance is disabled by default.
        domain = _setup_domain()
        try:
            with domain.domain_context():
                _register_handler(domain)

                engine = Engine(domain, test_mode=True)
                assert engine._dlq_maintenance is None
        finally:
            domain.close()

    @pytest.mark.no_test_domain
    def test_engine_run_starts_each_kind_of_component_in_order(self, caplog):
        domain = _setup_domain()
        domain.config["server"]["dlq"]["enabled"] = True
        # Stream subscriptions turn on the outbox, so the engine wires an
        # outbox processor.
        domain.config["server"]["default_subscription_type"] = "stream"
        domain.config["outbox"]["enabled"] = True
        # The maintenance loop sleeps between cycles, so shutdown cancels it
        # once this drain window ends.
        domain.config["server"]["drain_timeout"] = 0.1
        try:
            with domain.domain_context():
                domain.register(DLQMaintFeed)
                _register_handler(domain)
                domain.setup_database()

                engine = Engine(domain, test_mode=True)
                with caplog.at_level(logging.INFO, logger="protean.server.engine"):
                    engine.run()
        finally:
            domain.close()

        started = [
            r.getMessage()
            for r in caplog.records
            if r.getMessage().endswith("_started")
        ]
        assert started == [
            "engine.subscription_started",
            "engine.broker_subscription_started",
            "engine.outbox_processor_started",
            "engine.dlq_maintenance_started",
        ]


class TestDLQMaintenanceShutdown:
    @pytest.mark.no_test_domain
    @pytest.mark.asyncio
    async def test_shutdown_sets_keep_going_false(self):
        domain = _setup_domain()
        try:
            with domain.domain_context():
                domain.init(traverse=False)

                task = DLQMaintenanceTask(Engine(domain, test_mode=True))
                assert task.keep_going is True
                await task.shutdown()
                assert task.keep_going is False
        finally:
            domain.close()


class TestDLQMaintenancePerStreamException:
    @pytest.mark.no_test_domain
    @pytest.mark.asyncio
    async def test_stream_exception_does_not_abort_cycle(self, caplog):
        domain = _setup_domain(_dlq_config())

        try:
            with domain.domain_context():
                _register_handler(domain)

                class FailingTrimBroker(FakeBroker):
                    def dlq_trim(self, dlq_stream, older_than):
                        if "fail" in dlq_stream:
                            raise RuntimeError("trim failed")
                        return super().dlq_trim(dlq_stream, older_than)

                fake_broker = FailingTrimBroker()
                engine = Engine(domain, test_mode=True)
                domain.brokers._brokers = {"default": fake_broker}

                task = DLQMaintenanceTask(engine)
                dlq_stream = _get_dlq_stream(domain)
                task._dlq_stream_brokers = [
                    ("fail:dlq", "default"),
                    (dlq_stream, "default"),
                ]

                with caplog.at_level(logging.ERROR, logger=_LOGGER):
                    await task._maintenance_cycle()
        finally:
            domain.close()

        assert [call[0] for call in fake_broker._trim_calls] == [dlq_stream]
        assert len(_messages(caplog, "dlq_maintenance.stream_maintenance_failed")) == 1
