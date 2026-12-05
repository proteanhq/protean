"""A process manager gets an ``id`` field however it is declared."""

import pytest

from protean import Aggregate, Domain, Event, ProcessManager, handle
from protean.core.process_manager import BaseProcessManager
from protean.fields import Identifier, String
from protean.utils.reflection import declared_fields

pytestmark = pytest.mark.no_test_domain


def test_a_registered_subclass_of_base_process_manager_gets_an_id():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name = String()

    class OrderPlaced(Event, domain=shop, part_of=Order):
        order_id = Identifier()

    class Fulfilment(BaseProcessManager):
        order_id = Identifier()
        state = String()

        @handle(OrderPlaced, start=True, correlate="order_id")
        def on_placed(self, event): ...

    shop.register(Fulfilment, aggregates=[Order])
    shop.init(traverse=False)

    assert sorted(declared_fields(Fulfilment)) == ["id", "order_id", "state"]


def test_an_abstract_process_manager_gets_no_id():
    class Base(ProcessManager, abstract=True):
        state = String()

    assert sorted(declared_fields(Base)) == ["state"]
