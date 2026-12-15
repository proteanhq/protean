from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Subscriber,
    current_domain,
    handle,
)
from protean.fields import Identifier, String
from protean.utils.eventing import Message

domain = Domain(name="Fulfilment")
domain.config["command_processing"] = "sync"


# --8<-- [start:subscriber]
class ImportedOrder(Aggregate):
    external_id: Identifier(required=True)
    source: String(required=True)
    subject: String()


class ImportOrder(Command, part_of=ImportedOrder):
    external_id: Identifier(required=True)
    source: String(required=True)
    subject: String()


class ExternalOrderSubscriber(Subscriber, stream="external-orders"):
    def __call__(self, payload: dict) -> None:
        message = Message.from_cloudevent(payload)

        # Access the event data
        order_id = message.data["order_id"]

        # Access CloudEvents-specific attributes
        source = message.metadata.extensions["ce_source"]
        subject = message.metadata.extensions.get("ce_subject")

        # Translate into a domain command
        current_domain.process(
            ImportOrder(external_id=order_id, source=source, subject=subject)
        )


# --8<-- [end:subscriber]


class ImportedOrderCommandHandler(CommandHandler, part_of=ImportedOrder):
    @handle(ImportOrder)
    def import_order(self, command: ImportOrder) -> None:
        current_domain.repository_for(ImportedOrder).add(
            ImportedOrder(
                external_id=command.external_id,
                source=command.source,
                subject=command.subject,
            )
        )


domain.init()
