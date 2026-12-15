from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    handle,
)
from protean.fields import Auto, Float, Identifier
from protean.utils.globals import current_domain

domain = Domain(name="Orders")
domain.config["command_processing"] = "sync"
domain.config["event_processing"] = "sync"


class Order(Aggregate):
    order_id: Auto(identifier=True)
    total: Float(required=True)

    def place(self):
        self.raise_(OrderPlaced(order_id=self.order_id, total=self.total))


class OrderPlaced(Event, part_of=Order):
    order_id: Identifier(required=True)
    total: Float(required=True)


class PlaceOrder(Command, part_of=Order):
    total: Float(required=True)


class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place(self, command: PlaceOrder):
        order = Order(total=command.total)
        order.place()
        current_domain.repository_for(Order).add(order)


# --8<-- [start:round_trip]
from protean.utils.eventing import Message


def publish(broker, event):
    """Service A: publish the event as a CloudEvent."""
    message = Message.from_domain_object(event)
    broker.publish("shared-topic", message.to_cloudevent())


def consume(broker):
    """Service B: consume the CloudEvent and rebuild the event."""
    result = broker.get_next("shared-topic", "fulfillment")
    if result is None:  # Nothing published yet, or the topic is drained
        return None
    identifier, cloud_event = result
    message = Message.from_cloudevent(cloud_event)
    event = message.to_domain_object()  # Works if the type is registered
    broker.ack("shared-topic", identifier, "fulfillment")
    return event


# --8<-- [end:round_trip]


class SharedTopicPublisher(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        publish(current_domain.brokers["default"], event)


domain.init()
