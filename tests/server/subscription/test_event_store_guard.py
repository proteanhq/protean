from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Subscriber,
)
from protean.fields import Identifier, String
from protean.server.subscription import (
    event_store_multi_worker_error,
    event_store_subscription_handlers,
)
from protean.server.subscription.profiles import SubscriptionType
from protean.utils.mixins import handle


class Order(Aggregate):
    order_id = Identifier(identifier=True)
    name = String()


class OrderPlaced(Event):
    order_id = Identifier()
    name = String()


class PlaceOrder(Command):
    order_id = Identifier()
    name = String()


class OrderSummary(Projection):
    order_id = Identifier(identifier=True)
    name = String()


class TestEventStoreSubscriptionHandlers:
    def test_detects_event_store_handler(self, test_domain):
        class OrderEventHandler(
            EventHandler,
            part_of=Order,
            subscription_type=SubscriptionType.EVENT_STORE,
        ):
            @handle(OrderPlaced)
            def on_placed(self, event):
                pass

        test_domain.register(OrderEventHandler)

        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.init(traverse=False)

        offenders = event_store_subscription_handlers(test_domain)
        assert offenders == ["OrderEventHandler"]

    def test_detects_event_store_via_server_default(self, test_domain):
        test_domain.config["server"]["default_subscription_type"] = "event_store"

        class OrderEventHandler(EventHandler, part_of=Order):
            @handle(OrderPlaced)
            def on_placed(self, event):
                pass

        test_domain.register(OrderEventHandler)

        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.init(traverse=False)

        offenders = event_store_subscription_handlers(test_domain)
        assert offenders == ["OrderEventHandler"]

    def test_detects_event_store_command_handler(self, test_domain):
        class OrderCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_type=SubscriptionType.EVENT_STORE,
        ):
            @handle(PlaceOrder)
            def place(self, command):
                pass

        test_domain.register(OrderCommandHandler)

        test_domain.register(Order)
        test_domain.register(PlaceOrder, part_of=Order)
        test_domain.init(traverse=False)

        assert event_store_subscription_handlers(test_domain) == ["OrderCommandHandler"]

    def test_detects_event_store_projector(self, test_domain):
        class OrderProjector(
            Projector,
            projector_for=OrderSummary,
            aggregates=[Order],
            subscription_type=SubscriptionType.EVENT_STORE,
        ):
            @handle(OrderPlaced)
            def on_placed(self, event):
                pass

        test_domain.register(OrderProjector)

        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.register(OrderSummary)
        test_domain.init(traverse=False)

        assert event_store_subscription_handlers(test_domain) == ["OrderProjector"]

    def test_detects_event_store_process_manager(self, test_domain):
        class OrderProcessManager(
            ProcessManager,
            stream_categories=["test::order"],
            subscription_type=SubscriptionType.EVENT_STORE,
        ):
            order_id = Identifier()

            @handle(OrderPlaced, start=True, correlate="order_id")
            def on_placed(self, event):
                self.order_id = event.order_id

        test_domain.register(OrderProcessManager)

        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.init(traverse=False)

        assert event_store_subscription_handlers(test_domain) == ["OrderProcessManager"]

    # The guard stops `protean server --workers N>1`. A false positive would
    # block a multi-worker domain that uses only stream or broker subscriptions.
    def test_reports_multiple_offenders_across_groups_omitting_stream(
        self, test_domain
    ):
        test_domain.config["server"]["default_subscription_type"] = "stream"

        class EventStoreEventHandler(
            EventHandler,
            part_of=Order,
            subscription_type=SubscriptionType.EVENT_STORE,
        ):
            @handle(OrderPlaced)
            def on_placed(self, event):
                pass

        test_domain.register(EventStoreEventHandler)

        class StreamEventHandler(EventHandler, part_of=Order):
            @handle(OrderPlaced)
            def on_placed(self, event):
                pass

        test_domain.register(StreamEventHandler)

        class EventStoreCommandHandler(
            CommandHandler,
            part_of=Order,
            subscription_type=SubscriptionType.EVENT_STORE,
        ):
            @handle(PlaceOrder)
            def place(self, command):
                pass

        test_domain.register(EventStoreCommandHandler)

        test_domain.register(Order)
        test_domain.register(OrderPlaced, part_of=Order)
        test_domain.register(PlaceOrder, part_of=Order)
        test_domain.init(traverse=False)

        # Event handlers are iterated before command handlers; the stream event
        # handler is excluded even though it shares the domain.
        assert event_store_subscription_handlers(test_domain) == [
            "EventStoreEventHandler",
            "EventStoreCommandHandler",
        ]

    def test_broker_subscriber_only_domain_is_empty(self, test_domain):
        """Broker subscribers use a multi-worker-safe path and are excluded."""

        class OrderSubscriber(Subscriber, stream="orders"):
            def __call__(self, data):
                pass

        test_domain.register(OrderSubscriber)

        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert event_store_subscription_handlers(test_domain) == []

    def test_empty_domain_is_empty(self, test_domain):
        test_domain.register(Order)
        test_domain.init(traverse=False)

        assert event_store_subscription_handlers(test_domain) == []


class TestEventStoreMultiWorkerError:
    def test_message_names_handlers_worker_count_and_ways_forward(self):
        message = event_store_multi_worker_error(["HandlerA", "HandlerB"], 4)

        assert "4 workers" in message
        assert "- HandlerA" in message
        assert "- HandlerB" in message
        assert "single worker" in message
        assert 'subscription_type = "stream"' in message
        assert "--allow-event-store-multiworker" in message
