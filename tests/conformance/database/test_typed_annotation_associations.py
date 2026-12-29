import pytest

from protean import Aggregate, Entity, ValueObject
from protean.fields import HasMany, HasOne, Reference, field
from protean.port.database import DatabaseCapabilities


class Price(ValueObject):
    amount: float | None = None
    currency: str | None = field(max_length=3, default=None)


class Parcel(Aggregate):
    name: str = field(max_length=50)
    items: list["ParcelItem"] = HasMany("ParcelItem")
    label: "ParcelLabel | None" = HasOne("ParcelLabel")
    price: Price | None = None


class ParcelItem(Entity, part_of=Parcel):
    sku: str = field(max_length=50)
    parcel: "Parcel | None" = Reference("Parcel")


class ParcelLabel(Entity, part_of=Parcel):
    text: str | None = field(max_length=50, default=None)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Price)
    test_domain.register(Parcel)
    test_domain.register(ParcelItem)
    test_domain.register(ParcelLabel)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestTypedAnnotationPersistence:
    def test_aggregate_with_no_children_round_trips(self, test_domain):
        parcel = Parcel(name="empty")
        test_domain.repository_for(Parcel).add(parcel)

        loaded = test_domain.repository_for(Parcel).get(parcel.id)
        assert loaded.items == []
        assert loaded.label is None
        assert loaded.price is None

    def test_children_and_value_object_round_trip(self, test_domain):
        parcel = Parcel(
            name="full",
            items=[ParcelItem(sku="a"), ParcelItem(sku="b")],
            label=ParcelLabel(text="fragile"),
            price=Price(amount=9.5, currency="USD"),
        )
        test_domain.repository_for(Parcel).add(parcel)

        loaded = test_domain.repository_for(Parcel).get(parcel.id)
        assert sorted(i.sku for i in loaded.items) == ["a", "b"]
        assert all(i.parcel_id == parcel.id for i in loaded.items)
        assert loaded.label.text == "fragile"
        assert loaded.price == Price(amount=9.5, currency="USD")

    def test_add_and_remove_children_on_a_loaded_aggregate(self, test_domain):
        parcel = Parcel(name="growing", items=[ParcelItem(sku="a")])
        test_domain.repository_for(Parcel).add(parcel)

        loaded = test_domain.repository_for(Parcel).get(parcel.id)
        loaded.items.append(ParcelItem(sku="b"))
        loaded.items.remove(next(i for i in loaded.items if i.sku == "a"))
        test_domain.repository_for(Parcel).add(loaded)

        reloaded = test_domain.repository_for(Parcel).get(parcel.id)
        assert [i.sku for i in reloaded.items] == ["b"]
