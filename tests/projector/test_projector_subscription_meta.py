# Event handlers and process managers accept the same ``subscription_type``,
# ``subscription_profile`` and ``subscription_config`` options.

import pytest

from protean import Aggregate, Event, Projection, Projector
from protean.fields import Identifier, String
from protean.utils.mixins import handle


class Order(Aggregate):
    name: String(max_length=50)


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(identifier=True)
    name: String()


class OrderSummary(Projection):
    order_id: Identifier(identifier=True)
    name: String(max_length=50)


class OrderProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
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


class TestSubscriptionMetaViaDecorator:
    def test_subscription_type_via_decorator(self, test_domain):
        class StreamProjector(
            Projector,
            projector_for=OrderSummary,
            aggregates=[Order],
            subscription_type="stream",
        ):
            @handle(OrderPlaced)
            def on_order_placed(self, event):
                pass

        test_domain.register(StreamProjector)

        assert StreamProjector.meta_.subscription_type == "stream"

    def test_subscription_profile_via_decorator(self, test_domain):
        class FastProjector(
            Projector,
            projector_for=OrderSummary,
            aggregates=[Order],
            subscription_profile="fast",
        ):
            @handle(OrderPlaced)
            def on_order_placed(self, event):
                pass

        test_domain.register(FastProjector)

        assert FastProjector.meta_.subscription_profile == "fast"

    def test_subscription_config_via_decorator(self, test_domain):
        class ConfiguredProjector(
            Projector,
            projector_for=OrderSummary,
            aggregates=[Order],
            subscription_config={"batch_size": 100},
        ):
            @handle(OrderPlaced)
            def on_order_placed(self, event):
                pass

        test_domain.register(ConfiguredProjector)

        assert ConfiguredProjector.meta_.subscription_config == {"batch_size": 100}


class TestSubscriptionMetaViaRegister:
    def test_subscription_type_via_register(self, test_domain):
        class RegProjector(
            Projector,
            projector_for=OrderSummary,
            aggregates=[Order],
            subscription_type="event_store",
        ):
            @handle(OrderPlaced)
            def on_order_placed(self, event):
                pass

        test_domain.register(RegProjector)
        assert RegProjector.meta_.subscription_type == "event_store"

    def test_subscription_profile_via_register(self, test_domain):
        class RegProjector2(
            Projector,
            projector_for=OrderSummary,
            aggregates=[Order],
            subscription_profile="backfill",
        ):
            @handle(OrderPlaced)
            def on_order_placed(self, event):
                pass

        test_domain.register(RegProjector2)
        assert RegProjector2.meta_.subscription_profile == "backfill"

    def test_subscription_config_via_register(self, test_domain):
        class RegProjector3(
            Projector,
            projector_for=OrderSummary,
            aggregates=[Order],
            subscription_config={"max_retries": 3},
        ):
            @handle(OrderPlaced)
            def on_order_placed(self, event):
                pass

        test_domain.register(RegProjector3)
        assert RegProjector3.meta_.subscription_config == {"max_retries": 3}
