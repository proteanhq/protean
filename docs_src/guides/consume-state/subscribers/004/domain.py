# --8<-- [start:imports]
import logging

from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.fields import Identifier, List, String, Text
from protean.utils.globals import current_domain, g
from protean.utils.query import Q

logger = logging.getLogger(__name__)
# --8<-- [end:imports]

domain = Domain(name="Shipping", config={"command_processing": "sync"})


class Shipment(Aggregate):
    order_id: Identifier(required=True)
    items: List(content_type=String)


class ProcessedMessage(Aggregate):
    message_id: Text(required=True)


class CreateShipment(Command, part_of=Shipment):
    order_id: Identifier(required=True)
    items: List(content_type=String)


class ShipmentCommandHandler(CommandHandler, part_of=Shipment):
    @handle(CreateShipment)
    def create(self, command: CreateShipment) -> None:
        current_domain.repository_for(Shipment).add(
            Shipment(order_id=command.order_id, items=command.items)
        )


# --8<-- [start:subscriber]
class OrderSubscriber(Subscriber, stream="orders"):
    def __call__(self, payload: dict) -> None:
        msg = g.message_in_context

        # Use the message ID for idempotency
        message_id = msg.metadata.headers.id
        repo = current_domain.repository_for(ProcessedMessage)
        if repo.exists(Q(message_id=message_id)):
            logger.info(f"Already processed {message_id}, skipping")
            return

        # Process the message
        current_domain.process(
            CreateShipment(order_id=payload["order_id"], items=payload["items"])
        )

        # Record that we processed this message
        repo.add(ProcessedMessage(message_id=message_id))


# --8<-- [end:subscriber]

domain.init()
