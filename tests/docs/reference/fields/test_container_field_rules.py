"""The container fields page: refused values, and the columns of a value object."""

from datetime import date
from decimal import Decimal
from typing import Any

import pytest

from protean import Aggregate, ValueObject
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import computed, field


class Address(ValueObject):
    city: str | None = None
    zip_code: str | None = None


class DeliveryAddress(Address):
    gate_code: str | None = None


class Customer(Aggregate):
    name: str
    shipping_address: Address | None = None


class Supplier(Aggregate):
    name: str
    address: Address


class Survey(Aggregate):
    answers: list[Any] = field(default_factory=list)


class Invoice(Aggregate):
    net: int

    @computed
    def gross(self) -> int:
        return self.net * 2


@pytest.fixture(autouse=True)
def domain(test_domain):
    for aggregate in (Customer, Supplier, Survey, Invoice):
        test_domain.register(aggregate)
    test_domain.init(traverse=False)
    return test_domain


@pytest.mark.parametrize(
    "value, message",
    [
        ("Pune", "Input should be an instance of Address"),
        (None, "Input should be an instance of Address"),
        (
            {"city": "Pune"},
            (
                "Expected an Address object and got a dict. "
                "Build it with Address.from_dict(...)."
            ),
        ),
    ],
)
def test_a_required_value_object_field_takes_only_an_instance(value, message):
    with pytest.raises(ValidationError) as exc:
        Supplier(name="Acme", address=value)

    assert exc.value.messages == {"address": [message]}


def test_to_dict_gives_none_for_an_optional_field_with_no_value():
    assert Customer(name="Asha").to_dict()["shipping_address"] is None


def test_a_query_names_an_inner_field_and_refuses_the_value_object(domain):
    repo = domain.repository_for(Customer)
    repo.add(Customer(name="Asha", shipping_address=Address(city="Pune")))

    found = repo.query.filter(shipping_address__city="Pune").all().items
    assert [customer.name for customer in found] == ["Asha"]

    with pytest.raises(KeyError):
        repo.query.filter(shipping_address=Address(city="Pune")).all()


def test_an_empty_value_object_loads_as_none_only_when_optional(domain):
    customer = Customer(name="Asha", shipping_address=Address())
    supplier = Supplier(name="Acme", address=Address())
    domain.repository_for(Customer).add(customer)
    domain.repository_for(Supplier).add(supplier)

    with domain.domain_context():
        loaded = domain.repository_for(Customer).get(customer.id)
        assert loaded.shipping_address is None
        loaded = domain.repository_for(Supplier).get(supplier.id)
        assert loaded.address == Address()


def test_a_save_refuses_a_subclass_that_adds_fields(domain):
    customer = Customer(
        name="Asha", shipping_address=DeliveryAddress(city="Pune", gate_code="42")
    )

    with pytest.raises(IncorrectUsageError):
        domain.repository_for(Customer).add(customer)


@pytest.mark.parametrize("event_sourced", [False, True])
def test_init_refuses_a_value_object_column_that_another_field_has(
    test_domain, event_sourced
):
    class Branch(Aggregate, event_sourced=event_sourced):
        address: Address | None = None
        address_city: str | None = None

    test_domain.register(Branch)

    with pytest.raises(IncorrectUsageError) as exc:
        test_domain.init(traverse=False)

    assert "address_city" in str(exc.value)


def test_a_list_with_no_item_type_takes_json_values():
    answers = ["yes", 4, 2.5, True, None, ["a"], {"b": 1}]

    assert Survey(answers=answers).answers == answers


@pytest.mark.parametrize("item", [Decimal("1.5"), date(2026, 1, 1), float("nan")])
def test_a_list_with_no_item_type_refuses_what_json_does_not_hold(item):
    with pytest.raises(ValidationError) as exc:
        Survey(answers=[item])

    assert "answers" in exc.value.messages


def test_model_dump_leaves_out_a_computed_value():
    invoice = Invoice(net=10)

    assert "gross" not in invoice.model_dump()
    assert invoice.to_dict()["gross"] == 20
