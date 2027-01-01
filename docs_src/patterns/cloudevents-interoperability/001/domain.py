from protean import Aggregate, Domain, Event, EventHandler


# --8<-- [start:producer]
class KafkaProducer:
    """Stands in for a Kafka client and keeps what it was asked to send."""

    def __init__(self):
        self.sent = []

    def send(self, topic, value):
        self.sent.append((topic, value))


kafka_producer = KafkaProducer()
# --8<-- [end:producer]


domain = Domain(name="Orders")
domain.config["event_processing"] = "sync"

# --8<-- [start:publisher]
import json

from protean import handle
from protean.fields import auto
from protean.utils.eventing import Message

type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    total: float

    def place(self):
        self.raise_(OrderPlaced(order_id=self.order_id, total=self.total))


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId
    total: float


class OrderEventPublisher(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_order_placed(self, event: OrderPlaced) -> None:
        message = Message.from_domain_object(event)
        cloud_event = message.to_cloudevent()

        kafka_producer.send(
            topic="order-events",
            value=json.dumps(cloud_event).encode(),
        )


# --8<-- [end:publisher]

domain.init()
