from protean import Aggregate, Command, ProcessManager
from protean.fields import Auto, Identifier


def next_id():
    return 7


class Order(Aggregate):
    order_id = Auto(
        identifier=True, identity_strategy="function", identity_function=next_id
    )


class Invoice(Aggregate):
    invoice_id = Auto(identifier=True, identity_function=next_id)


class Customer(Aggregate):
    customer_id = Auto(identifier=True, default=next_id)


class Shipment(Aggregate):
    shipment_id = Identifier(
        identifier=True, description="Key", default_factory=next_id
    )


class Unnamed(Aggregate):
    unnamed_id = Auto(identifier=True, identity_function="next_id")


class Receipt(Aggregate):
    number = Auto(identity_function=next_id)


class PlaceOrder(Command):
    order_id = Auto(identifier=True, identity_function=next_id)


class Fulfilment(ProcessManager):
    ticket_id = Auto(identifier=True, identity_function=next_id)
