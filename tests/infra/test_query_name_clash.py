"""``Domain.init()`` gives each stored attribute one query name, or refuses the element."""

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import Identifier, Reference, String, field
from protean.fields import ValueObject as ValueObjectField


class Address(ValueObject):
    city: String(max_length=50)


def _refusal(test_domain, *elements):
    for element in elements:
        test_domain.register(element)
    with pytest.raises(IncorrectUsageError) as err:
        test_domain.init(traverse=False)
    return str(err.value)


def _query_names(test_domain, *elements):
    for element in elements:
        test_domain.register(element)
    test_domain.init(traverse=False)
    names = test_domain.repository_for(elements[-1])._dao.query_names
    return {key: name.stored for key, name in names.names.items()}


def test_a_field_with_the_name_of_a_path_raises(test_domain):
    class Parcel(Aggregate):
        ship = ValueObjectField(Address)
        ship__city = String(max_length=50)

    assert _refusal(test_domain, Address, Parcel) == (
        "Fields `ship__city` and `ship` of `Parcel` both take the query name "
        "`ship__city`. Rename one of the fields."
    )


def test_a_field_with_the_name_of_a_link_raises(test_domain):
    class Order(Aggregate):
        label = String(max_length=50)

    class Note(Aggregate):
        order = Reference(Order, referenced_as="order_ref")
        order_id = String(max_length=50)

    assert _refusal(test_domain, Order, Note) == (
        "Fields `order_id` and `order` of `Note` both take the query name "
        "`order_id`. Rename one of the fields."
    )


def test_a_field_that_shares_the_column_of_a_link_is_one_attribute(test_domain):
    class Order(Aggregate):
        label = String(max_length=50)

    class Note(Aggregate):
        order = Reference(Order)
        order_id = Identifier()

    names = _query_names(test_domain, Order, Note)

    assert names["order_id"] == "order_id"
    assert "order" not in names


@pytest.mark.parametrize("via_first", [True, False])
def test_each_of_two_links_goes_by_its_own_name_in_either_order(test_domain, via_first):
    class Worker(Entity):
        name: str

    if via_first:

        class Person(Aggregate):
            lead: Worker | None = field(default=None, via="lead_id")
            workers: list[Worker] = field(default_factory=list)

    else:

        class Person(Aggregate):
            workers: list[Worker] = field(default_factory=list)
            lead: Worker | None = field(default=None, via="lead_id")

    test_domain.register(Person)
    test_domain.register(Worker, part_of=Person)
    test_domain.init(traverse=False)

    names = test_domain.repository_for(Worker)._dao.query_names.names
    assert {key: name.stored for key, name in names.items()} == {
        "id": "id",
        "name": "name",
        "lead_id": "lead_id",
        "person_id": "person_id",
    }


class TestALeadingDash:
    MESSAGE = (
        "`{}` of `Parcel` stores under `-c`. A leading `-` in a sort key means "
        "descending order, so give it a stored name that starts with another "
        "character."
    )

    def test_on_a_field_raises(self, test_domain):
        class Parcel(Aggregate):
            code = String(max_length=50, referenced_as="-c")

        assert _refusal(test_domain, Parcel) == self.MESSAGE.format("code")

    def test_on_a_value_object_attribute_raises(self, test_domain):
        class Place(ValueObject):
            city = String(max_length=50, referenced_as="-c")

        class Parcel(Aggregate):
            ship = ValueObjectField(Place)

        assert _refusal(test_domain, Place, Parcel) == (
            self.MESSAGE.format("ship__city")
        )

    def test_on_a_link_raises(self, test_domain):
        class Crate(Aggregate):
            label = String(max_length=50)

        class Parcel(Aggregate):
            crate = Reference(Crate, referenced_as="-c")

        assert _refusal(test_domain, Crate, Parcel) == self.MESSAGE.format("crate_id")

    def test_inside_a_name_is_kept(self, test_domain):
        class Parcel(Aggregate):
            code = String(max_length=50, referenced_as="c-1")

        assert _query_names(test_domain, Parcel)["code"] == "c-1"
