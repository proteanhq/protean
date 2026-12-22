"""The eligible Order slice, whose ``to_ir()`` emits the ADR-0041 worked example."""

from protean import Aggregate, Command, Domain, Event, Projection, Projector, handle
from protean.fields.simple import String

domain = Domain(name="Ordering", root_path=".")


class OrderCreated(Event, part_of="Order", domain=domain):
    # ``max_length=None`` opts out of the default String max, so the surfaced
    # ``order_id`` reference is a plain ``string`` (ADR-0041 worked example).
    order_id = String(max_length=None, required=True)
    name = String(max_length=100, required=True)


class Order(Aggregate, domain=domain):
    name = String(max_length=100, required=True)


class CreateOrder(Command, part_of="Order", domain=domain):
    name = String(max_length=100, required=True)


class OrderSummary(Projection, domain=domain):
    # An ``Identifier`` key would record ``max_length: 36`` in the IR, and the ADR
    # worked example gives the key as a plain ``string(key)``.
    order_id = String(max_length=None, required=True, identifier=True)
    # The grammar has no optional form, so an optional field would make the emitter
    # refuse the slice. The ADR worked example declares the projection's ``name`` as
    # required.
    name = String(max_length=100, required=True)


class OrderProjector(
    Projector, projector_for=OrderSummary, aggregates=[Order], domain=domain
):
    @handle(OrderCreated)
    def on_order_created(self, event):
        pass


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
