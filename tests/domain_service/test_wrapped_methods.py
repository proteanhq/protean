"""Which methods of a domain service run its invariants."""

import asyncio
import functools

import pytest

from protean.core.aggregate import Aggregate
from protean.core.domain_service import DomainService
from protean.core.entity import invariant
from protean.exceptions import ValidationError


class Order(Aggregate):
    quantity: int = 1
    status: str = "PENDING"

    @invariant.post
    def quantity_must_not_be_negative(self):
        if self.quantity < 0:
            raise ValidationError({"quantity": ["is negative"]})


class Inventory(Aggregate):
    quantity: int = 0


def logged(method):
    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        return method(*args, **kwargs)

    return wrapper


class PlaceOrder(DomainService, part_of=[Order, Inventory]):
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

    @logged
    def place_logged(self):
        self.checks.append("body")

    @property
    def summary(self):
        return list(self.checks)

    async def place_async(self):
        self.checks.append("body")

    def place_in_steps(self):
        self.checks.append("body")
        yield

    @classmethod
    def describe(cls, order):
        return order.status

    @staticmethod
    def describe_static(order):
        return order.status

    @classmethod
    def class_name(cls, element):
        return type(element).__name__

    @staticmethod
    def class_name_static(element):
        return type(element).__name__


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Inventory)
    test_domain.register(PlaceOrder)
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


def test_a_method_under_a_wraps_decorator_runs_no_invariant():
    service = PlaceOrder(Order(), Inventory(quantity=0))

    service.place_logged()

    assert service.checks == ["body"]


def test_a_property_runs_no_invariant():
    service = PlaceOrder(Order(), Inventory(quantity=0))

    assert service.summary == []


def test_an_async_method_runs_the_post_invariants_before_its_body():
    service = PlaceOrder(Order(), Inventory(quantity=5))

    asyncio.run(service.place_async())

    assert service.checks == ["pre", "post", "body"]


def test_a_generator_method_runs_the_post_invariants_before_its_body():
    service = PlaceOrder(Order(), Inventory(quantity=5))

    list(service.place_in_steps())

    assert service.checks == ["pre", "post", "body"]


@pytest.mark.parametrize("method", ["describe", "describe_static"])
def test_a_class_or_static_method_runs_the_invariants_of_its_first_argument(method):
    order = Order()

    assert getattr(PlaceOrder, method)(order) == "PENDING"

    order.__dict__["quantity"] = -1
    with pytest.raises(ValidationError) as exc:
        getattr(PlaceOrder, method)(order)
    assert exc.value.messages == {"quantity": ["is negative"]}


@pytest.mark.parametrize("method", ["describe", "describe_static"])
def test_a_class_or_static_method_refuses_a_list_as_its_first_argument(method):
    with pytest.raises(AttributeError, match="_invariants"):
        getattr(PlaceOrder, method)([Order()])


@pytest.mark.parametrize("method", ["describe", "describe_static"])
def test_a_class_or_static_method_called_on_an_instance_raises(method):
    service = PlaceOrder(Order(), Inventory(quantity=5))

    with pytest.raises(TypeError):
        getattr(service, method)(Order())
    assert service.checks == ["pre"]


@pytest.mark.parametrize("method", ["class_name", "class_name_static"])
def test_a_class_or_static_method_called_on_an_instance_receives_the_instance(method):
    service = PlaceOrder(Order(), Inventory(quantity=5))

    assert getattr(service, method)() == "PlaceOrder"
    assert service.checks == ["pre", "post"]


def test_a_class_method_called_on_an_instance_runs_the_pre_invariants_first():
    service = PlaceOrder(Order(), Inventory(quantity=0))

    with pytest.raises(ValidationError) as exc:
        service.describe(Order())
    assert exc.value.messages == {"_service": ["Out of stock"]}
