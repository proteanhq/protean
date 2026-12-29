"""Translate ERP user payloads into RegisterCustomer commands in a subscriber.

Usage:
    domain.brokers["default"].publish(
        "erp_user_events",
        {
            "event_type": "user.created",
            "data": {
                "userId": "USR-001",
                "firstName": "Alice",
                "lastName": "Johnson",
                "emailAddress": "alice@example.com",
            },
        },
    )
    # ERPUserSubscriber turns the payload into a RegisterCustomer command.
"""

import logging

from protean import Aggregate, Command, CommandHandler, Domain, Subscriber, handle
from protean.exceptions import ObjectNotFoundError
from protean.fields import field

domain = Domain()
domain.config["message_processing"] = "sync"
domain.config["command_processing"] = "sync"

logger = logging.getLogger(__name__)


class Customer(Aggregate):
    """A person who buys from the business."""

    name: str = field(max_length=100)
    email: str = field(max_length=254)
    source: str = field(max_length=50, default="direct")


class RegisterCustomer(Command, part_of="Customer"):
    """A request to register a customer, in this domain's own terms."""

    customer_id: str
    name: str = field(max_length=100)
    email: str = field(max_length=254)
    source: str = field(max_length=50, default="erp")


class CustomerCommandHandler(CommandHandler, part_of=Customer):
    """Handles the commands that change a Customer."""

    @handle(RegisterCustomer)
    def register_customer(self, command: RegisterCustomer):
        repository = domain.repository_for(Customer)
        try:
            repository.get(command.customer_id)
        except ObjectNotFoundError:
            repository.add(
                Customer(
                    id=command.customer_id,
                    name=command.name,
                    email=command.email,
                    source=command.source,
                )
            )
        else:
            return  # The customer exists. The ERP can send the same message twice.


class ERPUserSubscriber(Subscriber, stream="erp_user_events"):
    """Translates ERP user events into this domain's commands."""

    def __call__(self, payload: dict) -> None:
        event_type = payload.get("event_type", "")

        if event_type == "user.created":
            self._handle_user_created(payload["data"])
        else:
            logger.warning("Unknown ERP event type: %s", event_type)

    def _handle_user_created(self, data: dict) -> None:
        command = RegisterCustomer(
            customer_id=data["userId"],
            name=f"{data['firstName']} {data['lastName']}",
            email=data["emailAddress"],
            source="erp",
        )
        domain.process(command)


domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        domain.brokers["default"].publish(
            "erp_user_events",
            {
                "event_type": "user.created",
                "data": {
                    "userId": "USR-001",
                    "firstName": "Alice",
                    "lastName": "Johnson",
                    "emailAddress": "alice@example.com",
                },
            },
        )

        customer = domain.repository_for(Customer).get("USR-001")
        print(f"Customer: {customer.name} ({customer.email}), source={customer.source}")
        assert customer.name == "Alice Johnson"
        assert customer.email == "alice@example.com"
        assert customer.source == "erp"
        print("Anti-corruption layer working correctly!")
