from datetime import UTC, datetime, timedelta
from unittest.mock import patch
from uuid import uuid4

import pytest
from opentelemetry.sdk.metrics import MeterProvider as SDKMeterProvider
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider as SDKTracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from protean import (
    Aggregate,
    Event,
    EventHandler,
    Projection,
    Projector,
    Subscriber,
    apply,
)
from protean.core.projector import on
from protean.domain import Processing
from protean.fields import auto
from protean.server import Engine
from protean.server.observatory.metrics import (
    _hand_rolled_metrics,
    _register_infrastructure_gauges,
    _scrape_cache,
)
from protean.server.subscription.stream_subscription import StreamSubscription
from protean.utils import fqn
from protean.utils.eventing import Message
from protean.utils.mixins import handle
from protean.utils.telemetry import (
    _DOMAIN_METRICS_KEY,
    DomainMetrics,
    _NoOpCounter,
    _NoOpHistogram,
    get_domain_metrics,
)


class Registered(Event, part_of="User"):
    id: str | None = None
    email: str | None = None
    name: str | None = None


class User(Aggregate, event_sourced=True):
    email: str | None = None
    name: str | None = None

    @apply
    def on_registered(self, event: Registered) -> None:
        self.id = event.id
        self.email = event.email
        self.name = event.name


class UserEventHandler(EventHandler, part_of=User):
    @handle(Registered)
    def on_registered(self, event: Registered) -> None:
        pass


class FailingEventHandler(EventHandler, part_of=User):
    @handle(Registered)
    def on_registered(self, event: Registered) -> None:
        raise RuntimeError("Handler exploded")


class SucceedingSubscriber(Subscriber, stream="test_stream"):
    def __call__(self, data: dict):
        pass


class FailingSubscriber(Subscriber, stream="fail_stream"):
    def __call__(self, data: dict):
        raise Exception("Subscriber failed")


def _init_telemetry_in_memory(domain):
    resource = Resource.create({"service.name": domain.normalized_name})

    span_exporter = InMemorySpanExporter()
    tracer_provider = SDKTracerProvider(resource=resource)
    tracer_provider.add_span_processor(SimpleSpanProcessor(span_exporter))

    metric_reader = InMemoryMetricReader()
    meter_provider = SDKMeterProvider(resource=resource, metric_readers=[metric_reader])

    domain._otel_tracer_provider = tracer_provider
    domain._otel_meter_provider = meter_provider
    domain._otel_init_attempted = True

    return span_exporter, metric_reader


def _get_metric(metric_reader, name: str):
    data = metric_reader.get_metrics_data()
    for resource_metric in data.resource_metrics:
        for scope_metric in resource_metric.scope_metrics:
            for metric in scope_metric.metrics:
                if metric.name == name:
                    return metric
    return None


def _get_metric_data_points(metric_reader, name: str) -> list:
    metric = _get_metric(metric_reader, name)
    if metric is None:
        return []
    return list(metric.data.data_points)


def _make_event_message(test_domain) -> Message:
    identifier = str(uuid4())
    user = User(id=identifier, email="test@example.com", name="Test")
    user.raise_(Registered(id=identifier, email="test@example.com", name="Test"))
    return Message.from_domain_object(user._events[-1])


def _make_stream_subscription(test_domain, handler_cls=UserEventHandler, **overrides):
    engine = Engine(test_domain, test_mode=True)
    sub = StreamSubscription(
        engine=engine,
        stream_category="test::user",
        handler=handler_cls,
        messages_per_tick=10,
        blocking_timeout_ms=100,
        max_retries=overrides.pop("max_retries", 3),
        retry_delay_seconds=overrides.pop("retry_delay_seconds", 0),
        enable_dlq=overrides.pop("enable_dlq", True),
    )
    for key, value in overrides.items():
        setattr(sub, key, value)
    return sub


async def _deliver_events(sub, count: int = 1) -> list:
    """Publish ``count`` events to the domain broker and read them back."""
    await sub.initialize()
    for _ in range(count):
        sub.broker.publish(
            sub.stream_category, _make_event_message(sub.engine.domain).to_dict()
        )
    batch = await sub.get_next_batch_of_messages()
    assert len(batch) == count
    return batch


def _make_broker_subscription(test_domain, subscriber_cls, **overrides):
    engine = Engine(test_domain, test_mode=True)
    sub = engine._broker_subscriptions[fqn(subscriber_cls)]
    for key, value in overrides.items():
        setattr(sub, key, value)
    return sub


async def _deliver_payload(sub) -> list:
    """Publish one payload to the subscriber's broker stream and read it back."""
    sub.broker.publish(sub.stream_name, {"data": "test"})
    batch = await sub.get_next_batch_of_messages()
    assert len(batch) == 1
    return batch


class TestStreamSubscriptionMessagesProcessed:
    @pytest.fixture(autouse=True)
    def setup(self, test_domain):
        test_domain.config["event_processing"] = Processing.ASYNC.value
        test_domain.register(User)
        test_domain.register(Registered)
        test_domain.register(UserEventHandler)
        test_domain.register(FailingEventHandler)
        test_domain.init(traverse=False)

    @pytest.fixture()
    def telemetry(self, test_domain):
        _, metric_reader = _init_telemetry_in_memory(test_domain)
        yield metric_reader
        if hasattr(test_domain, _DOMAIN_METRICS_KEY):
            delattr(test_domain, _DOMAIN_METRICS_KEY)

    @pytest.mark.asyncio
    async def test_successful_messages_accumulate_with_duration(
        self, test_domain, telemetry
    ):
        metric_reader = telemetry
        sub = _make_stream_subscription(test_domain, UserEventHandler)
        batch = await _deliver_events(sub, count=3)

        assert await sub.process_batch(batch, stream="test::user") == 3

        points = _get_metric_data_points(
            metric_reader, "protean.subscription.messages_processed"
        )
        ok_points = [p for p in points if dict(p.attributes).get("status") == "ok"]
        assert len(ok_points) == 1
        assert ok_points[0].value == 3
        assert dict(ok_points[0].attributes)["subscription"] == "UserEventHandler"
        assert dict(ok_points[0].attributes)["stream"] == "test::user"

        durations = _get_metric_data_points(
            metric_reader, "protean.subscription.processing_duration"
        )
        assert len(durations) == 1
        assert durations[0].sum > 0
        assert durations[0].count == 3
        assert dict(durations[0].attributes)["subscription"] == "UserEventHandler"

    @pytest.mark.asyncio
    async def test_failure_increments_counter_with_error(self, test_domain, telemetry):
        metric_reader = telemetry
        sub = _make_stream_subscription(test_domain, FailingEventHandler)
        batch = await _deliver_events(sub)

        await sub.process_batch(batch, stream="test::user")

        points = _get_metric_data_points(
            metric_reader, "protean.subscription.messages_processed"
        )
        assert len(points) >= 1
        error_points = [
            p for p in points if dict(p.attributes).get("status") == "error"
        ]
        assert len(error_points) == 1
        assert error_points[0].value == 1

        durations = _get_metric_data_points(
            metric_reader, "protean.subscription.processing_duration"
        )
        assert [d.count for d in durations] == [1]


class TestStreamSubscriptionRetries:
    @pytest.fixture(autouse=True)
    def setup(self, test_domain):
        test_domain.config["event_processing"] = Processing.ASYNC.value
        test_domain.register(User)
        test_domain.register(Registered)
        test_domain.register(FailingEventHandler)
        test_domain.init(traverse=False)

    @pytest.fixture()
    def telemetry(self, test_domain):
        _, metric_reader = _init_telemetry_in_memory(test_domain)
        yield metric_reader
        if hasattr(test_domain, _DOMAIN_METRICS_KEY):
            delattr(test_domain, _DOMAIN_METRICS_KEY)

    @pytest.mark.asyncio
    async def test_each_retry_increments_counter(self, test_domain, telemetry):
        metric_reader = telemetry
        sub = _make_stream_subscription(
            test_domain,
            FailingEventHandler,
            retry_delay_seconds=0,
            max_retries=5,
        )
        batch = await _deliver_events(sub)

        await sub.process_batch(batch, stream="test::user")

        points = _get_metric_data_points(metric_reader, "protean.subscription.retries")
        assert len(points) == 1
        assert points[0].value == 1
        assert dict(points[0].attributes)["subscription"] == "FailingEventHandler"

        # Process the same message again, as a re-delivery would.
        await sub.process_batch(batch, stream="test::user")

        points = _get_metric_data_points(metric_reader, "protean.subscription.retries")
        assert sum(p.value for p in points) == 2


class TestStreamSubscriptionDLQRouted:
    @pytest.fixture(autouse=True)
    def setup(self, test_domain):
        test_domain.config["event_processing"] = Processing.ASYNC.value
        test_domain.register(User)
        test_domain.register(Registered)
        test_domain.register(FailingEventHandler)
        test_domain.init(traverse=False)

    @pytest.fixture()
    def telemetry(self, test_domain):
        _, metric_reader = _init_telemetry_in_memory(test_domain)
        yield metric_reader
        if hasattr(test_domain, _DOMAIN_METRICS_KEY):
            delattr(test_domain, _DOMAIN_METRICS_KEY)

    @pytest.mark.asyncio
    async def test_dlq_increments_counter(self, test_domain, telemetry):
        metric_reader = telemetry
        sub = _make_stream_subscription(
            test_domain,
            FailingEventHandler,
            retry_delay_seconds=0,
            max_retries=1,
            enable_dlq=True,
        )
        batch = await _deliver_events(sub)

        # First attempt: retry count 1 reaches max_retries 1, so the message
        # goes to the DLQ.
        await sub.process_batch(batch, stream="test::user")

        points = _get_metric_data_points(
            metric_reader, "protean.subscription.dlq_routed"
        )
        assert len(points) >= 1
        assert points[0].value == 1
        assert dict(points[0].attributes)["subscription"] == "FailingEventHandler"
        assert dict(points[0].attributes)["stream"] == "test::user"
        assert len(sub.broker.read(sub.dlq_stream, "dlq-check", 10)) == 1


class TestBrokerSubscriptionMessagesProcessed:
    @pytest.fixture(autouse=True)
    def setup(self, test_domain):
        test_domain.config["message_processing"] = Processing.ASYNC.value
        test_domain.register(SucceedingSubscriber)
        test_domain.register(FailingSubscriber)
        test_domain.init(traverse=False)

    @pytest.fixture()
    def telemetry(self, test_domain):
        _, metric_reader = _init_telemetry_in_memory(test_domain)
        yield metric_reader
        if hasattr(test_domain, _DOMAIN_METRICS_KEY):
            delattr(test_domain, _DOMAIN_METRICS_KEY)

    @pytest.mark.asyncio
    async def test_success_increments_counter_and_records_duration(
        self, test_domain, telemetry
    ):
        metric_reader = telemetry
        sub = _make_broker_subscription(test_domain, SucceedingSubscriber)
        batch = await _deliver_payload(sub)

        assert await sub.process_batch(batch) == 1

        points = _get_metric_data_points(
            metric_reader, "protean.subscription.messages_processed"
        )
        assert len(points) >= 1
        ok_points = [p for p in points if dict(p.attributes).get("status") == "ok"]
        assert len(ok_points) == 1
        assert ok_points[0].value == 1
        assert dict(ok_points[0].attributes)["subscription"] == "SucceedingSubscriber"

        durations = _get_metric_data_points(
            metric_reader, "protean.subscription.processing_duration"
        )
        assert len(durations) >= 1
        assert durations[0].sum > 0
        assert durations[0].count == 1
        assert dict(durations[0].attributes)["subscription"] == "SucceedingSubscriber"

    @pytest.mark.asyncio
    async def test_failure_increments_error_and_retry_counters(
        self, test_domain, telemetry
    ):
        metric_reader = telemetry
        sub = _make_broker_subscription(
            test_domain, FailingSubscriber, retry_delay_seconds=0, max_retries=3
        )
        batch = await _deliver_payload(sub)

        await sub.process_batch(batch)

        points = _get_metric_data_points(
            metric_reader, "protean.subscription.messages_processed"
        )
        assert len(points) >= 1
        error_points = [
            p for p in points if dict(p.attributes).get("status") == "error"
        ]
        assert len(error_points) == 1
        assert error_points[0].value == 1

        durations = _get_metric_data_points(
            metric_reader, "protean.subscription.processing_duration"
        )
        assert [d.count for d in durations] == [1]

        retries = _get_metric_data_points(metric_reader, "protean.subscription.retries")
        assert len(retries) >= 1
        assert retries[0].value == 1
        assert dict(retries[0].attributes)["subscription"] == "FailingSubscriber"


class TestBrokerSubscriptionDLQRouted:
    @pytest.fixture(autouse=True)
    def setup(self, test_domain):
        test_domain.config["message_processing"] = Processing.ASYNC.value
        test_domain.register(FailingSubscriber)
        test_domain.init(traverse=False)

    @pytest.fixture()
    def telemetry(self, test_domain):
        _, metric_reader = _init_telemetry_in_memory(test_domain)
        yield metric_reader
        if hasattr(test_domain, _DOMAIN_METRICS_KEY):
            delattr(test_domain, _DOMAIN_METRICS_KEY)

    @pytest.mark.asyncio
    async def test_dlq_increments_counter(self, test_domain, telemetry):
        metric_reader = telemetry
        sub = _make_broker_subscription(
            test_domain,
            FailingSubscriber,
            retry_delay_seconds=0,
            max_retries=1,
            enable_dlq=True,
        )
        batch = await _deliver_payload(sub)

        # First failure: retry count reaches max_retries, so the message goes
        # to the DLQ.
        await sub.process_batch(batch)

        points = _get_metric_data_points(
            metric_reader, "protean.subscription.dlq_routed"
        )
        assert len(points) >= 1
        assert points[0].value == 1
        assert dict(points[0].attributes)["subscription"] == "FailingSubscriber"
        assert len(sub.broker.read(sub.dlq_stream, "dlq-check", 10)) == 1


class TestEngineObservableGauges:
    @pytest.fixture(autouse=True)
    def setup(self, test_domain):
        test_domain.config["event_processing"] = Processing.ASYNC.value
        test_domain.register(User)
        test_domain.register(Registered)
        test_domain.register(UserEventHandler)
        test_domain.init(traverse=False)

    @pytest.fixture()
    def telemetry(self, test_domain):
        _, metric_reader = _init_telemetry_in_memory(test_domain)
        yield metric_reader
        if hasattr(test_domain, _DOMAIN_METRICS_KEY):
            delattr(test_domain, _DOMAIN_METRICS_KEY)

    def test_running_engine_reports_up_uptime_and_subscriptions(
        self, test_domain, telemetry
    ):
        metric_reader = telemetry
        # Creating the engine registers the gauges.
        engine = Engine(test_domain, test_mode=True)

        expected_count = len(engine._subscriptions) + len(engine._broker_subscriptions)
        # The engine needs subscriptions, or the active_subscriptions assertion
        # compares 0 with 0.
        assert expected_count > 0

        up = _get_metric_data_points(metric_reader, "protean.engine.up")
        assert len(up) >= 1
        assert up[0].value == 1

        uptime = _get_metric_data_points(metric_reader, "protean.engine.uptime_seconds")
        assert len(uptime) >= 1
        assert uptime[0].value >= 0

        active = _get_metric_data_points(
            metric_reader, "protean.engine.active_subscriptions"
        )
        assert len(active) >= 1
        assert active[0].value == expected_count

    def test_engine_up_reports_zero_when_shutting_down(self, test_domain, telemetry):
        metric_reader = telemetry
        engine = Engine(test_domain, test_mode=True)
        engine.shutting_down = True

        points = _get_metric_data_points(metric_reader, "protean.engine.up")
        assert len(points) >= 1
        assert points[0].value == 0


class TestSubscriptionMetricsInDomainMetrics:
    @pytest.fixture()
    def telemetry(self, test_domain):
        _, metric_reader = _init_telemetry_in_memory(test_domain)
        yield metric_reader
        if hasattr(test_domain, _DOMAIN_METRICS_KEY):
            delattr(test_domain, _DOMAIN_METRICS_KEY)

    def test_every_instrument_is_noop_without_otel(self, test_domain):
        with patch("protean.utils.telemetry._OTEL_AVAILABLE", False):
            metrics = DomainMetrics(test_domain)

        instruments = list(vars(metrics).values())
        assert instruments
        assert all(isinstance(i, _NoOpCounter | _NoOpHistogram) for i in instruments)

    def test_subscription_counters_accept_attributes(self, test_domain, telemetry):
        metric_reader = telemetry
        metrics = get_domain_metrics(test_domain)
        attrs = {
            "subscription": "TestHandler",
            "handler": "TestHandler",
            "stream": "test::stream",
        }

        metrics.subscription_messages_processed.add(1, {**attrs, "status": "ok"})
        metrics.subscription_retries.add(1, attrs)
        metrics.subscription_dlq_routed.add(1, attrs)
        metrics.subscription_processing_duration.record(0.5, attrs)

        for name in [
            "protean.subscription.messages_processed",
            "protean.subscription.retries",
            "protean.subscription.dlq_routed",
            "protean.subscription.processing_duration",
        ]:
            points = _get_metric_data_points(metric_reader, name)
            assert len(points) >= 1, f"No data points for {name}"


class StateStoredUserRegistered(Event, part_of="StateStoredUser"):
    id: str | None = None
    email: str | None = None
    name: str | None = None


class StateStoredUser(Aggregate):
    email: str | None = None
    name: str | None = None

    @apply
    def on_registered(self, event: StateStoredUserRegistered) -> None:
        self.id = event.id
        self.email = event.email
        self.name = event.name


class LagProjection(Projection):
    user_id: str = auto(identifier=True)
    name: str | None = None


class LagProjector(
    Projector, projector_for=LagProjection, aggregates=[StateStoredUser]
):
    @on(StateStoredUserRegistered)
    def on_registered(self, event: StateStoredUserRegistered):
        pass


def _seed_lagging(test_domain, seconds_behind: int = 120) -> None:
    """Write events and a position that trails head by a fixed wall-clock gap.

    The position message carries a timestamp ``seconds_behind`` in the past and
    a position below head, so the event-store subscription reports a positive
    ``lag`` and a positive ``lag_seconds``.
    """
    with test_domain.domain_context():
        store = test_domain.event_store._adapter
        category = LagProjector.meta_.stream_categories[0]
        for i in range(3):
            store.write_message(f"{category}-{i}", "Registered", {"user_id": str(i)})
        old = (datetime.now(UTC) - timedelta(seconds=seconds_behind)).isoformat()
        store.write_message(
            f"position-{fqn(LagProjector)}-{category}",
            "Read",
            {"position": 0},
            metadata={"headers": {"time": old}},
        )


class TestSubscriptionLagSecondsGauge:
    @pytest.fixture(autouse=True)
    def _elements(self, test_domain):
        test_domain.register(StateStoredUser)
        test_domain.register(StateStoredUserRegistered)
        test_domain.register(LagProjection)
        test_domain.register(LagProjector)
        test_domain.init(traverse=False)

    @pytest.fixture(autouse=True)
    def _clear_scrape_cache(self):
        _scrape_cache.clear()
        yield
        _scrape_cache.clear()

    def test_gauge_emits_seconds_behind_on_scrape(self, test_domain):
        """The OTel gauge is registered and reports the projector's seconds behind.

        The store stamps the position record at write time. The test moves the
        collection clock 300 seconds past that time, so the gauge reports a known
        value. A just-written record would give a gap under a millisecond.
        """
        _seed_lagging(test_domain)
        _, metric_reader = _init_telemetry_in_memory(test_domain)

        _register_infrastructure_gauges([test_domain])

        future = datetime.now(UTC) + timedelta(seconds=300)
        with patch.object(test_domain.clock, "now", return_value=future):
            metric = _get_metric(metric_reader, "protean.subscription.lag_seconds")
            assert metric is not None
            # The shared gauge loop sets no unit, so this gauge has its own
            # registration with an explicit unit. Scrapers then label it as
            # seconds.
            assert metric.unit == "s"

            points = list(metric.data.data_points)
            point = next(
                p for p in points if p.attributes.get("handler") == "LagProjector"
            )
        # A caught-up subscription reports 0.0. A value near 300 comes only from
        # the elapsed-time branch.
        assert point.value == pytest.approx(300, abs=30)

    def test_hand_rolled_fallback_emits_seconds_behind(self, test_domain):
        """The hand-rolled text carries the seconds-behind value for the projector."""
        _seed_lagging(test_domain)

        # The store stamps the position at write time, so moving the clock 300
        # seconds past it gives a known value.
        future = datetime.now(UTC) + timedelta(seconds=300)
        with patch.object(test_domain.clock, "now", return_value=future):
            text = _hand_rolled_metrics([test_domain])

        assert "# HELP protean_subscription_lag_seconds" in text
        assert "# TYPE protean_subscription_lag_seconds gauge" in text
        assert "protean_subscription_lag_seconds{" in text
        assert 'handler="LagProjector"' in text

        line = next(
            ln
            for ln in text.splitlines()
            if ln.startswith("protean_subscription_lag_seconds{")
            and 'handler="LagProjector"' in ln
        )
        value = float(line.rsplit(" ", 1)[1])
        assert value == pytest.approx(300, abs=30)

    def test_gauge_skips_seconds_when_none(self, test_domain):
        """A status whose ``lag_seconds`` is None emits no OTel data point.

        A scraper would read a data point as ``0.0``. The count-based lag gauge
        and this gauge both call ``_subscription_observations``, which skips a
        None value. A projector with no written position trails head by a real
        message count. It has no timestamp to measure seconds from.
        """
        with test_domain.domain_context():
            store = test_domain.event_store._adapter
            category = LagProjector.meta_.stream_categories[0]
            for i in range(3):
                store.write_message(
                    f"{category}-{i}", "Registered", {"user_id": str(i)}
                )
        _, metric_reader = _init_telemetry_in_memory(test_domain)

        _register_infrastructure_gauges([test_domain])
        points = _get_metric_data_points(
            metric_reader, "protean.subscription.lag_seconds"
        )
        lag_points = _get_metric_data_points(
            metric_reader, "protean.subscription.consumer_lag"
        )

        assert not any(p.attributes.get("handler") == "LagProjector" for p in points)
        # The status was collected, and only the None seconds were skipped.
        assert any(
            p.attributes.get("handler") == "LagProjector" and p.value > 0
            for p in lag_points
        )
