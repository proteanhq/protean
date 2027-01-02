"""A link of ``0`` is stored and read back, and a parent with the identifier ``0`` keeps its children (#3297)."""

import pytest

from protean import Aggregate, Entity
from protean.fields import field
from protean.fields.association import _Reference
from protean.port.database import DatabaseCapabilities


class Customer(Aggregate):
    id: int = field(identifier=True)
    name: str | None = None


class Booking(Aggregate):
    label: str | None = None
    customer = _Reference("Customer")


class Depot(Aggregate):
    id: int = field(identifier=True)
    crates: list["Crate"] = field(default_factory=list)


class Crate(Entity, part_of="Depot"):
    label: str | None = None


class Warehouse(Aggregate):
    id: int = field(identifier=True)
    pallets: list["Pallet"] = field(via="stored_in", default_factory=list)


class Pallet(Entity, part_of=Warehouse):
    label: str | None = None


class Consignment(Aggregate):
    id: int = field(identifier=True)
    parcels: list["Parcel"] = field(via="sent_in", default_factory=list)
    returns: list["Parcel"] = field(via="returned_in", default_factory=list)


class Parcel(Entity, part_of=Consignment):
    label: str | None = None


class Truck(Aggregate):
    id: int = field(identifier=True)
    permit: "Permit | None" = None


class Permit(Entity, part_of="Truck"):
    label: str | None = None


class Dock(Aggregate):
    number: int = field(identifier=True)
    cranes: list["Crane"] = field(default_factory=list)


class Crane(Entity, part_of=Dock):
    label: str | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Customer,
        Booking,
        Depot,
        Crate,
        Warehouse,
        Pallet,
        Consignment,
        Parcel,
        Truck,
        Permit,
        Dock,
        Crane,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_a_reference_moved_to_zero_returns_the_target_with_that_identifier(
    db, test_domain
):
    customers = test_domain.repository_for(Customer)
    customers.add(Customer(id=0, name="zero"))
    customers.add(Customer(id=7, name="seven"))
    booking = Booking(label="b", customer_id=7)
    assert booking.customer.name == "seven"

    booking.customer_id = 0

    assert booking.customer_id == 0
    assert booking.customer.name == "zero"

    repo = test_domain.repository_for(Booking)
    repo.add(booking)
    loaded = repo.get(booking.id)
    assert loaded.customer_id == 0
    assert loaded.customer.name == "zero"


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_a_further_link_moved_to_zero_returns_the_parent_with_that_identifier(
    db, test_domain
):
    consignments = test_domain.repository_for(Consignment)
    consignments.add(Consignment(id=0))
    consignments.add(Consignment(id=7))
    parcel = Parcel(label="p", returned_in=7)
    assert parcel.consignment.id == 7

    parcel.returned_in = 0

    assert parcel.returned_in == 0
    assert parcel.consignment.id == 0


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.parametrize(
    "link, expected", [("sent_in", (0, 8)), ("returned_in", (7, 0))]
)
def test_either_of_two_links_is_stored_as_zero(db, test_domain, link, expected):
    parcel = Parcel(label="p", sent_in=7, returned_in=8)

    setattr(parcel, link, 0)

    assert (parcel.sent_in, parcel.returned_in) == expected
    dao = test_domain.repository_for(Parcel)._dao
    dao.save(parcel)
    row = dao.get(parcel.id)
    assert (row.sent_in, row.returned_in) == expected


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.parametrize(
    "parent_cls, child_cls, identifier, children, link",
    [
        pytest.param(Depot, Crate, "id", "crates", "depot_id", id="string-part-of"),
        pytest.param(Warehouse, Pallet, "id", "pallets", "stored_in", id="via"),
        pytest.param(Dock, Crane, "number", "cranes", "dock_id", id="renamed-id"),
    ],
)
def test_a_parent_with_the_identifier_zero_keeps_its_child_list(
    db, test_domain, parent_cls, child_cls, identifier, children, link
):
    repo = test_domain.repository_for(parent_cls)
    repo.add(parent_cls(**{identifier: 0, children: [child_cls(label="first")]}))

    loaded = repo.get(0)
    assert [child.label for child in getattr(loaded, children)] == ["first"]
    assert getattr(getattr(loaded, children)[0], link) == 0

    getattr(loaded, children).append(child_cls(label="second"))
    repo.add(loaded)

    stored = getattr(repo.get(0), children)
    assert sorted(child.label for child in stored) == ["first", "second"]
    assert [getattr(child, link) for child in stored] == [0, 0]


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_a_parent_with_the_identifier_zero_keeps_each_child_in_its_own_list(
    db, test_domain
):
    repo = test_domain.repository_for(Consignment)
    repo.add(
        Consignment(
            id=0, parcels=[Parcel(label="sent")], returns=[Parcel(label="returned")]
        )
    )

    loaded = repo.get(0)

    assert [parcel.label for parcel in loaded.parcels] == ["sent"]
    assert [parcel.label for parcel in loaded.returns] == ["returned"]
    sent, returned = loaded.parcels[0], loaded.returns[0]
    assert (sent.sent_in, sent.returned_in) == (0, None)
    assert (returned.sent_in, returned.returned_in) == (None, 0)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_a_parent_with_the_identifier_zero_keeps_its_single_child(db, test_domain):
    repo = test_domain.repository_for(Truck)
    repo.add(Truck(id=0, permit=Permit(label="permit")))

    loaded = repo.get(0)

    assert loaded.permit is not None
    assert loaded.permit.label == "permit"
    assert loaded.permit.truck_id == 0
