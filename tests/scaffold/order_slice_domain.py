"""The eligible Order slice, whose ``to_ir()`` emits the ADR-0041 worked example."""

from protean import Aggregate, Command, Domain, Event, Projection, Projector, handle
from protean.fields import field

domain = Domain(name="Ordering", root_path=".")


class OrderCreated(Event, part_of="Order", domain=domain):
    # No ``max_length``, so the surfaced ``order_id`` reference is a plain
    # ``string`` (ADR-0041 worked example).
    order_id: str
    name: str = field(max_length=100)


class Order(Aggregate, domain=domain):
    name: str = field(max_length=100)


class CreateOrder(Command, part_of="Order", domain=domain):
    name: str = field(max_length=100)


class OrderSummary(Projection, domain=domain):
    order_id: str = field(identifier=True, max_length=36)
    # The grammar has no optional form, so an optional field would make the emitter
    # refuse the slice. The ADR worked example declares the projection's ``name`` as
    # required.
    name: str = field(max_length=100)


class OrderProjector(
    Projector, projector_for=OrderSummary, aggregates=[Order], domain=domain
):
    @handle(OrderCreated)
    def on_order_created(self, event):
        pass


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
