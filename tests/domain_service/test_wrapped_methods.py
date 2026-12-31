"""Which methods of a domain service run its invariants."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.domain_service import BaseDomainService
from protean.core.entity import invariant
from protean.exceptions import ValidationError


class Order(BaseAggregate):
    quantity: int = 1
    status: str = "PENDING"

    @invariant.post
    def quantity_must_not_be_negative(self):
        if self.quantity < 0:
            raise ValidationError({"quantity": ["is negative"]})


class Inventory(BaseAggregate):
    quantity: int = 0


class PlaceOrder(BaseDomainService):
    def __init__(self, order, inventory):
        super().__init__(order, inventory)
        self.order = order
        self.inventory = inventory
        self.checks = []

    @invariant.pre
    def stock_should_cover_the_order(self):
        self.checks.append("pre")
        if self.inventory.quantity < self.order.quantity:
            raise ValidationError({"_service": ["Out of stock"]})

    @invariant.post
    def order_should_be_confirmed(self):
        self.checks.append("post")

    def __call__(self):
        self.order.status = "CONFIRMED"

    def place(self):
        self.order.status = "CONFIRMED"

    def place_and_report(self):
        self.place()
        return self._report()

    def _report(self):
        return list(self.checks)

    @classmethod
    def describe(cls, order):
        return order.status


class RecursingService(BaseDomainService):
    @invariant.pre
    def calls_a_public_method(self):
        self.operate()

    def operate(self):
        return None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Inventory)
    test_domain.register(PlaceOrder, part_of=[Order, Inventory])
    test_domain.register(RecursingService, part_of=[Order, Inventory])
    test_domain.init(traverse=False)


@pytest.mark.parametrize("operation", ["__call__", "place"])
def test_a_public_method_and_call_run_the_invariants_once_each(operation):
    service = PlaceOrder(Order(), Inventory(quantity=5))

    getattr(service, operation)()

    assert service.checks == ["pre", "post"]


@pytest.mark.parametrize("operation", ["__call__", "place"])
def test_a_failed_pre_invariant_stops_the_method(operation):
    service = PlaceOrder(Order(), Inventory(quantity=0))

    with pytest.raises(ValidationError) as exc:
        getattr(service, operation)()

    assert exc.value.messages == {"_service": ["Out of stock"]}
    assert service.order.status == "PENDING"


def test_a_private_method_runs_no_invariant():
    service = PlaceOrder(Order(), Inventory(quantity=0))

    assert service._report() == []


def test_a_nested_public_call_runs_the_invariants_again():
    service = PlaceOrder(Order(), Inventory(quantity=5))

    # The report is built after the inner call and before the outer post check.
    assert service.place_and_report() == ["pre", "pre", "post"]
    assert service.checks == ["pre", "pre", "post", "post"]


def test_an_invariant_that_calls_a_public_method_recurses():
    service = RecursingService(Order(), Inventory())

    with pytest.raises(RecursionError):
        service.operate()


def test_a_class_method_runs_the_invariants_of_its_first_argument():
    order = Order()

    assert PlaceOrder.describe(order) == "PENDING"

    order.__dict__["quantity"] = -1
    with pytest.raises(ValidationError) as exc:
        PlaceOrder.describe(order)
    assert exc.value.messages == {"quantity": ["is negative"]}


def test_a_class_method_refuses_a_list_as_its_first_argument():
    with pytest.raises(AttributeError):
        PlaceOrder.describe([Order()])


def test_a_class_method_called_on_an_instance_raises():
    service = PlaceOrder(Order(), Inventory(quantity=5))

    with pytest.raises(TypeError):
        service.describe(Order())
    assert service.checks == ["pre"]


def test_a_class_method_called_on_an_instance_runs_the_pre_invariants_first():
    service = PlaceOrder(Order(), Inventory(quantity=0))

    with pytest.raises(ValidationError) as exc:
        service.describe(Order())
    assert exc.value.messages == {"_service": ["Out of stock"]}
