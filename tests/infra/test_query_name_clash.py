"""``Domain.init()`` gives each stored attribute one query name, or refuses the element."""

import pytest

from protean import Aggregate, DatabaseModel, Entity, ValueObject
from protean.exceptions import IncorrectUsageError
from protean.fields import field
from protean.fields.association import _Reference


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)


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
        ship: Address | None = None
        ship__city: str | None = field(max_length=50, default=None)

    assert _refusal(test_domain, Address, Parcel) == (
        "Fields `ship` and `ship__city` of `Parcel` both take the query name "
        "`ship__city`. Rename one of the fields."
    )


def test_a_field_with_the_default_name_of_a_via_link_leaves_the_link_its_own(
    test_domain,
):
    class Order(Aggregate):
        notes: list["Note"] = field(via="order_ref", default_factory=list)

    class Note(Entity, part_of=Order):
        order_id: str | None = field(max_length=50, default=None)

    names = _query_names(test_domain, Order, Note)

    assert names["order_id"] == "order_id"
    assert names["order_ref"] == "order_ref"


def test_a_field_that_shares_the_column_of_a_link_is_one_attribute(test_domain):
    class Order(Aggregate):
        label: str | None = field(max_length=50, default=None)

    class Note(Aggregate):
        order = _Reference(Order)
        order_id: str | None = None

    names = _query_names(test_domain, Order, Note)

    assert names["order_id"] == "order_id"
    assert "order" not in names


@pytest.mark.parametrize("via_first", [True, False])
def test_each_of_two_links_goes_by_its_own_name_in_either_order(test_domain, via_first):
    class Worker(Entity, part_of="Person"):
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
    test_domain.register(Worker)
    test_domain.init(traverse=False)

    names = test_domain.repository_for(Worker)._dao.query_names.names
    assert {key: name.stored for key, name in names.items()} == {
        "id": "id",
        "name": "name",
        "lead_id": "lead_id",
        "person_id": "person_id",
    }


def test_a_dash_inside_a_stored_name_is_kept(test_domain):
    class Parcel(Aggregate):
        code: str | None = field(max_length=50, default=None)

    class ParcelModel(DatabaseModel, part_of=Parcel, database_type="memory"):
        code = "c-1"

    test_domain.register(ParcelModel)

    assert _query_names(test_domain, Parcel)["code"] == "c-1"


def test_a_link_stored_under_a_leading_dash_raises(test_domain):
    class DashedReference(_Reference):
        def get_attribute_name(self):
            return "-c"

    class Carrier(Aggregate):
        name: str | None = None

    class Parcel(Aggregate):
        carrier = DashedReference(Carrier)

    assert _refusal(test_domain, Carrier, Parcel) == (
        "`carrier_id` of `Parcel` stores under `-c`. A leading `-` in a sort key "
        "means descending order, so give it a stored name that starts with another "
        "character."
    )
