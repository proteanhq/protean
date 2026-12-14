"""A slice whose aggregate factory raises its event, defined at module level.

The IR builder derives ``method_edges`` by matching an event construction in an
element's source against the registry's recorded qualname. A class defined inside a
test function has ``<locals>`` in its qualname. The builder then derives no edges. A
test that asserts the key is present would then pass for the wrong reason.

``test_aggregate_with_a_raising_factory_still_emits`` uses this slice to check that
the emitter drops the derived key and still emits the slice.
"""

from protean import Aggregate, Command, Domain, Event
from protean.fields.simple import String

domain = Domain(name="Ordering", root_path=".")


class OrderCreated(Event, part_of="Order", domain=domain):
    order_id = String(max_length=None, required=True)
    name = String(max_length=100, required=True)


class Order(Aggregate, domain=domain):
    name = String(max_length=100, required=True)

    @classmethod
    def create(cls, name):
        order = cls(name=name)
        event = OrderCreated(order_id=order.id, name=name)
        order.raise_(event)
        return order


class CreateOrder(Command, part_of="Order", domain=domain):
    name = String(max_length=100, required=True)


def build_ir() -> dict:
    domain.init(traverse=False)
    return domain.to_ir()
