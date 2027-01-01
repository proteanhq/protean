# --8<-- [start:model]
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    EventHandler,
    Projection,
    Projector,
    Subscriber,
    current_domain,
    handle,
)
from protean.fields import auto, field

domain = Domain(name="Sales")


# --8<-- [start:order]
type OrderId = str


class Order(Aggregate):
    order_id: OrderId = auto(identifier=True)
    customer_id: str
    total: float | None = field(min_value=0, default=None)
    status: str = "new"

    def place(self):
        self.status = "placed"
        self.raise_(OrderPlaced(order_id=self.order_id))  # Required


# --8<-- [end:order]


class OrderPlaced(Event, part_of=Order):
    order_id: OrderId


class PlaceOrder(Command, part_of=Order):
    customer_id: str


# --8<-- [end:model]


# --8<-- [start:sync_config]
domain.config["command_processing"] = "sync"
domain.config["event_processing"] = "sync"
# --8<-- [end:sync_config]


# --8<-- [start:check_handler]
def registered_handler():
    # Call this in a test or shell, after domain.init()
    with domain.domain_context():
        handlers = domain.command_handler_for(PlaceOrder(customer_id="cust-1"))
        print(handlers)  # Should show your handler class
        return handlers


# --8<-- [end:check_handler]


# --8<-- [start:command_handler]
class OrderCommandHandler(CommandHandler, part_of=Order):
    @handle(PlaceOrder)
    def place_order(self, command: PlaceOrder):
        order = Order(customer_id=command.customer_id)
        order.place()
        # This line is required -- without it, nothing is persisted
        current_domain.repository_for(Order).add(order)


# --8<-- [end:command_handler]


# --8<-- [start:event_handler]
# The handler must declare part_of matching the event's aggregate
class OrderEventHandler(EventHandler, part_of=Order):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced): ...


# --8<-- [end:event_handler]


# --8<-- [start:engine]
from protean.server import Engine


def process_pending_messages():
    engine = Engine(domain=domain, test_mode=True)
    engine.run()


# --8<-- [end:engine]


# --8<-- [start:script]
def all_orders():
    with domain.domain_context():
        repo = domain.repository_for(Order)
        orders = repo.query.all()
    return orders


# --8<-- [end:script]


# --8<-- [start:projection]
class OrderSummary(Projection):
    order_id: OrderId = auto(identifier=True)
    status: str | None = None


# --8<-- [end:projection]


# --8<-- [start:projector]
class OrderSummaryProjector(Projector, projector_for=OrderSummary, aggregates=[Order]):
    @handle(OrderPlaced)
    def on_placed(self, event: OrderPlaced):
        current_domain.repository_for(OrderSummary).add(
            OrderSummary(order_id=event.order_id, status="placed")
        )


# --8<-- [end:projector]


# --8<-- [start:setup_database]
def create_tables():
    with domain.domain_context():
        domain.setup_database()


# --8<-- [end:setup_database]


# --8<-- [start:subscriber]
class OrderSubscriber(Subscriber, stream="external_orders"):
    def __call__(self, payload: dict): ...


# --8<-- [end:subscriber]


# --8<-- [start:validation]
from protean.exceptions import ValidationError


def show_validation_errors():
    with domain.domain_context():
        try:
            Order(customer_id="", total=-5)
        except ValidationError as e:
            print(e.messages)
            # {'customer_id': ['String should have at least 1 character. To accept an empty value, set `min_length=0` on the field'],
            #  'total': ['Input should be greater than or equal to 0']}


# --8<-- [end:validation]


# --8<-- [start:causation_tree]
def causation_tree(correlation_id):
    with domain.domain_context():
        tree = domain.event_store.build_causation_tree(correlation_id)
        # Returns a CausationNode: the command, with its events as .children
    return tree


# --8<-- [end:causation_tree]

domain.init()


if __name__ == "__main__":
    with domain.domain_context():
        domain.process(PlaceOrder(customer_id="cust-1"))
    for order in all_orders():
        print(order.status)  # placed
