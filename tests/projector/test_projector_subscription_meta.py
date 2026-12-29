# Event handlers and process managers accept the same ``subscription_type``,
# ``subscription_profile`` and ``subscription_config`` options.

import pytest

from protean import Aggregate, Event, Projection, Projector
from protean.fields import auto, field
from protean.utils.mixins import handle


class Order(Aggregate):
    name: str | None = field(max_length=50, default=None)


class OrderPlaced(Event, part_of=Order):
    order_id: str = field(identifier=True)
    name: str | None = None


class OrderSummary(Projection):
    order_id: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)


class OrderProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_order_placed(self, event):
        pass


class StreamProjector(
    Projector,
    projector_for=OrderSummary,
    aggregates=[Order],
    subscription_type="stream",
):
    @handle(OrderPlaced)
    def on_order_placed(self, event):
        pass


class FastProjector(
    Projector,
    projector_for=OrderSummary,
    aggregates=[Order],
    subscription_profile="fast",
):
    @handle(OrderPlaced)
    def on_order_placed(self, event):
        pass


class ConfiguredProjector(
    Projector,
    projector_for=OrderSummary,
    aggregates=[Order],
    subscription_config={"batch_size": 100},
):
    @handle(OrderPlaced)
    def on_order_placed(self, event):
        pass


class EventStoreProjector(
    Projector,
    projector_for=OrderSummary,
    aggregates=[Order],
    subscription_type="event_store",
):
    @handle(OrderPlaced)
    def on_order_placed(self, event):
        pass


class BackfillProjector(
    Projector,
    projector_for=OrderSummary,
    aggregates=[Order],
    subscription_profile="backfill",
):
    @handle(OrderPlaced)
    def on_order_placed(self, event):
        pass


class RetryConfiguredProjector(
    Projector,
    projector_for=OrderSummary,
    aggregates=[Order],
    subscription_config={"max_retries": 3},
):
    @handle(OrderPlaced)
    def on_order_placed(self, event):
        pass


@pytest.fixture(autouse=True)
def register(test_domain):
    test_domain.register(Order)
    test_domain.register(OrderPlaced)
    test_domain.register(OrderSummary)
    test_domain.register(OrderProjector)
    test_domain.init(traverse=False)


class TestDefaultSubscriptionMeta:
    def test_default_subscription_type_is_none(self):
        assert OrderProjector.meta_.subscription_type is None

    def test_default_subscription_profile_is_none(self):
        assert OrderProjector.meta_.subscription_profile is None

    def test_default_subscription_config_is_empty_dict(self):
        assert OrderProjector.meta_.subscription_config == {}


class TestSubscriptionMetaViaClassKeyword:
    def test_subscription_type_via_class_keyword(self, test_domain):
        test_domain.register(StreamProjector)

        assert StreamProjector.meta_.subscription_type == "stream"

    def test_subscription_profile_via_class_keyword(self, test_domain):
        test_domain.register(FastProjector)

        assert FastProjector.meta_.subscription_profile == "fast"

    def test_subscription_config_via_class_keyword(self, test_domain):
        test_domain.register(ConfiguredProjector)

        assert ConfiguredProjector.meta_.subscription_config == {"batch_size": 100}


class TestSubscriptionMetaKeptOnRegistration:
    def test_subscription_type_kept_on_registration(self, test_domain):
        test_domain.register(EventStoreProjector)
        assert EventStoreProjector.meta_.subscription_type == "event_store"

    def test_subscription_profile_kept_on_registration(self, test_domain):
        test_domain.register(BackfillProjector)
        assert BackfillProjector.meta_.subscription_profile == "backfill"

    def test_subscription_config_kept_on_registration(self, test_domain):
        test_domain.register(RetryConfiguredProjector)
        assert RetryConfiguredProjector.meta_.subscription_config == {"max_retries": 3}
