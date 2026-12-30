"""A unique, identifier or index key ``str`` needs a ``max_length``, on the memory adapter.

An ``auto()`` identifier annotated ``str`` on the ``uuid`` strategy needs none.
"""

import pytest

from protean import Aggregate, Command, Domain, Entity, Event, Index, ValueObject
from protean.core.aggregate import BaseAggregate, apply
from protean.core.value_object import _value_object_from_entity
from protean.domain.context import has_domain_context
from protean.exceptions import ConfigurationError, IncorrectUsageError, ValidationError
from protean.fields import Auto, Identifier, String, Text, auto, field
from protean.fields import ValueObject as ValueObjectField
from protean.integrations.logging import SNAPSHOT_EVENT_DISCARDED
from protean.utils import fqn


class BasketOpened(Event, part_of="Basket"):
    basket_id: str


class ItemAdded(Event, part_of="Basket"):
    item_id: str


class Basket(Aggregate, event_sourced=True):
    items: list["Item"] = field(default_factory=list)

    @apply
    def opened(self, event: BasketOpened) -> None:
        self.id = event.basket_id

    @apply
    def item_added(self, event: ItemAdded) -> None:
        self.items.append(Item(id=event.item_id))


class Item(Entity, part_of=Basket):
    name: str | None = None


def use_function_strategy(test_domain, identity_type="string"):
    test_domain.config["identity_strategy"] = "function"
    test_domain.config["identity_type"] = identity_type
    test_domain._identity_function = lambda: "FN-1"


class TestUniqueStr:
    def test_a_unique_str_raises_at_registration(self, test_domain):
        class Coupon(Aggregate):
            code: str = field(unique=True)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Coupon)

        message = str(exc.value)
        assert "Aggregate `Coupon`" in message
        assert "`code`" in message
        assert "code: str = field(unique=True, max_length=...)" in message
        assert (
            "A unique, identifier or index key string needs a length, because MySQL "
            "and SQL Server refuse a key over a whole string column that has none."
        ) in message

    def test_an_unbounded_field_after_a_bounded_one_raises(self, test_domain):
        class Coupon(Aggregate):
            batch: str = field(unique=True, max_length=20)
            code: str = field(unique=True)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Coupon)

        assert "Aggregate `Coupon` declares `code` as unique" in str(exc.value)

    def test_a_unique_str_with_a_max_length_passes(self, test_domain):
        class Coupon(Aggregate):
            code: str = field(unique=True, max_length=20)

        test_domain.register(Coupon)
        test_domain.init(traverse=False)

        assert Coupon(code="SAVE10").code == "SAVE10"

    def test_a_unique_str_with_choices_raises(self, test_domain):
        class Coupon(Aggregate):
            code: str = field(unique=True, choices=["SAVE10", "SAVE20"])

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Coupon)

        assert "Aggregate `Coupon` declares `code` as unique" in str(exc.value)

    def test_a_unique_str_behind_a_later_alias_raises_at_init(self, test_domain):
        class Coupon(Aggregate):
            # ``CouponCode`` is bound only during ``init()``, so the field is deferred.
            code: "CouponCode" = field(unique=True)  # noqa: F821

        test_domain.register(Coupon)
        globals()["CouponCode"] = str
        try:
            with pytest.raises(IncorrectUsageError) as exc:
                test_domain.init(traverse=False)
        finally:
            del globals()["CouponCode"]

        assert "Aggregate `Coupon` declares `code` as unique" in str(exc.value)

    def test_an_entity_str_behind_a_later_alias_raises_at_init(self, test_domain):
        class Warehouse(Aggregate):
            bins: list["Bin"] = field(default_factory=list)

        class Bin(Entity, part_of=Warehouse):
            # ``BinLabel`` is bound only during ``init()``, so the field is deferred.
            label: "BinLabel" = field(unique=True)  # noqa: F821

        test_domain.register(Warehouse)
        test_domain.register(Bin)
        globals()["BinLabel"] = str
        try:
            with pytest.raises(IncorrectUsageError) as exc:
                test_domain.init(traverse=False)
        finally:
            del globals()["BinLabel"]

        assert "Entity `Bin` declares `label` as unique" in str(exc.value)

    def test_an_optional_unique_str_with_choices_raises(self, test_domain):
        class Coupon(Aggregate):
            code: str | None = field(
                default=None, unique=True, choices=["SAVE10", "SAVE20"]
            )

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Coupon)

        assert "Aggregate `Coupon` declares `code` as unique" in str(exc.value)

    def test_a_unique_int_with_choices_passes(self, test_domain):
        class Coupon(Aggregate):
            code: int = field(unique=True, choices=[1, 2])

        test_domain.register(Coupon)
        test_domain.init(traverse=False)

        assert Coupon(code=2).code == 2

    def test_domain_check_reports_a_unique_str_behind_a_later_alias(self, test_domain):
        class Coupon(Aggregate):
            # ``CouponCode`` is bound only during ``check()``, so the field is deferred.
            code: "CouponCode" = field(unique=True)  # noqa: F821

        test_domain.register(Coupon)
        globals()["CouponCode"] = str
        try:
            result = test_domain.check(traverse=False)
        finally:
            del globals()["CouponCode"]

        assert result["status"] == "fail"
        assert any(
            "Aggregate `Coupon` declares `code` as unique" in str(error)
            for error in result["errors"]
        )

    def test_a_unique_text_field_passes(self, test_domain):
        class Article(Aggregate):
            title = Text(unique=True)

        test_domain.register(Article)
        test_domain.init(traverse=False)

        assert Article(title="On types").title == "On types"


class TestIdentifierStr:
    def test_an_aggregate_identifier_str_raises(self, test_domain):
        class Product(Aggregate):
            sku: str = field(identifier=True)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Product)

        message = str(exc.value)
        assert "Aggregate `Product`" in message
        assert "`sku` as an identifier" in message
        assert "sku: str = field(identifier=True, max_length=...)" in message

    def test_an_entity_identifier_str_raises(self, test_domain):
        class Warehouse(Aggregate):
            bins: list["Bin"] = field(default_factory=list)

        class Bin(Entity, part_of=Warehouse):
            label: str = field(identifier=True)

        test_domain.register(Warehouse)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Bin)

        assert "Entity `Bin` declares `label` as an identifier" in str(exc.value)

    def test_an_identifier_str_with_a_max_length_passes(self, test_domain):
        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=13)

        test_domain.register(Product)
        test_domain.init(traverse=False)

        assert Product(sku="9780306406157").sku == "9780306406157"

    def test_an_event_sourced_identifier_str_raises(self, test_domain):
        class Ledger(Aggregate, event_sourced=True):
            ledger_id: str = field(identifier=True)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Ledger)

        assert "`ledger_id` as an identifier" in str(exc.value)


class TestStrOutsideTheRule:
    def test_a_plain_str_passes_registration_and_init(self, test_domain):
        class Customer(Aggregate):
            name: str

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert Customer(name="Ada").name == "Ada"

    def test_a_command_and_an_event_identifier_str_pass(self, test_domain):
        class Order(Aggregate):
            total: int = 0

        class PlaceOrder(Command, part_of=Order):
            ref: str = field(identifier=True)

        class OrderPlaced(Event, part_of=Order):
            ref: str = field(identifier=True)

        test_domain.register(Order)
        test_domain.register(PlaceOrder)
        test_domain.register(OrderPlaced)
        test_domain.init(traverse=False)

        assert PlaceOrder(ref="R-1").ref == "R-1"
        assert OrderPlaced(ref="R-1").ref == "R-1"


class TestAbstractAggregates:
    def test_an_abstract_aggregate_passes_and_its_subclass_raises(self, test_domain):
        @test_domain.aggregate(abstract=True)
        class Role:
            code: str = field(unique=True)

        class Admin(Role):
            pass

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Admin)

        assert "Aggregate `Admin` declares `code` as unique" in str(exc.value)

    def test_an_aggregate_registered_abstract_passes(self, test_domain):
        class AbstractRole(BaseAggregate):
            code: str = field(unique=True)

        test_domain.register(AbstractRole, abstract=True)

        assert fqn(AbstractRole) in test_domain.registry.aggregates

    def test_an_abstract_entity_passes_and_its_subclass_raises(self, test_domain):
        class Warehouse(Aggregate):
            bins: list["Shelf"] = field(default_factory=list)

        @test_domain.entity(abstract=True, part_of=Warehouse)
        class Storage:
            label: str = field(unique=True)

        class Shelf(Storage):
            pass

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Shelf, part_of=Warehouse)

        assert "Entity `Shelf` declares `label` as unique" in str(exc.value)

    def test_an_abstract_aggregate_passes_init(self, test_domain):
        @test_domain.aggregate(abstract=True)
        class Party:
            code: str = field(unique=True)

        test_domain.init(traverse=False)

        assert Party.meta_.abstract is True


class TestAutoIdentifier:
    def test_an_auto_identifier_passes_on_the_uuid_strategy(self, test_domain):
        class Customer(Aggregate):
            ref: str = auto(identifier=True)

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert len(Customer().ref) == 36

    def test_an_auto_identifier_raises_on_the_function_strategy(self, test_domain):
        class Customer(Aggregate):
            ref: str = auto(identifier=True)

        use_function_strategy(test_domain)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Customer)

        message = str(exc.value)
        assert "`ref` as an identifier" in message
        assert "ref: str = auto(identifier=True, max_length=...)" in message

    def test_the_registering_domain_sets_the_strategy(self, test_domain):
        class Customer(Aggregate):
            ref: str = auto(identifier=True)

        other = Domain(name="FunctionDomain")
        use_function_strategy(other)
        try:
            # ``test_domain`` stays the active domain, on the ``uuid`` strategy.
            with pytest.raises(IncorrectUsageError) as exc:
                other.register(Customer)
        finally:
            other.close()

        assert "`ref` as an identifier" in str(exc.value)

    def test_a_strategy_changed_after_registration_raises_at_init(self, test_domain):
        class Customer(Aggregate):
            ref: str = auto(identifier=True)

        test_domain.register(Customer)
        use_function_strategy(test_domain)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`ref` as an identifier" in str(exc.value)


class TestAddedIdOnTheFunctionStrategy:
    SNIPPET = "id: str = field(identifier=True, max_length=N, default_factory=...)"

    def test_an_aggregate_raises_at_init(self, test_domain):
        class Customer(Aggregate):
            name: str | None = None

        use_function_strategy(test_domain)
        test_domain.register(Customer)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        message = exc.value.args[0]["element"]
        assert "Aggregate `Customer` gets the added `id`" in message
        assert self.SNIPPET in message

    def test_an_entity_raises_at_init(self, test_domain):
        class Warehouse(Aggregate):
            code: str = field(identifier=True, max_length=10)
            bins: list["Bin"] = field(via="warehouse_code", default_factory=list)

        class Bin(Entity, part_of=Warehouse):
            name: str | None = None

        use_function_strategy(test_domain)
        test_domain.register(Warehouse)
        test_domain.register(Bin)

        with pytest.raises(ConfigurationError) as exc:
            test_domain.init(traverse=False)

        message = exc.value.args[0]["element"]
        assert "Entity `Bin` gets the added `id`" in message
        assert self.SNIPPET in message

    @pytest.mark.parametrize(
        "strategy, identity_type",
        [("uuid", "string"), ("function", "integer")],
        ids=["uuid-strategy", "integer-type"],
    )
    def test_other_identity_settings_pass(self, test_domain, strategy, identity_type):
        class Customer(Aggregate):
            name: str | None = None

        test_domain.config["identity_strategy"] = strategy
        test_domain.config["identity_type"] = identity_type
        if strategy == "function":
            test_domain._identity_function = lambda: 7
        test_domain.register(Customer)

        test_domain.init(traverse=False)

        assert Customer().id is not None

    def test_a_declared_identifier_with_a_length_passes(self, test_domain):
        class Customer(Aggregate):
            id: str = field(identifier=True, max_length=10, default_factory=str)

        use_function_strategy(test_domain)
        test_domain.register(Customer)

        test_domain.init(traverse=False)

    def test_an_abstract_aggregate_with_the_added_id_passes(self, test_domain):
        class Party(BaseAggregate):
            name: str | None = None

        use_function_strategy(test_domain)
        test_domain.register(Party, abstract=True)

        test_domain.init(traverse=False)

        assert Party.meta_.abstract is True

    def test_an_aggregate_with_no_identifier_passes(self, test_domain):
        class Counter(Aggregate, auto_add_id_field=False):
            total: int = 0

        use_function_strategy(test_domain)
        test_domain.register(Counter)

        test_domain.init(traverse=False)

        assert Counter(total=3).total == 3

    def test_domain_check_reports_it(self, test_domain):
        class Customer(Aggregate):
            name: str | None = None

        use_function_strategy(test_domain)
        test_domain.register(Customer)

        result = test_domain.check(traverse=False)

        assert result["status"] == "fail"
        assert any(
            "Aggregate `Customer` gets the added `id`" in str(error)
            for error in result["errors"]
        )


class TestGeneratedUuidTextLength:
    def test_a_37_character_id_raises(self, test_domain):
        class Customer(Aggregate):
            name: str | None = None

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Customer(id="a" * 37)

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"]
        }

    @pytest.mark.no_test_domain
    def test_a_37_character_id_raises_with_no_active_domain(self):
        domain = Domain(name="Inactive")
        try:

            class Customer(Aggregate, domain=domain):
                name: str | None = None

            domain.init(traverse=False)
            assert not has_domain_context()
            with pytest.raises(ValidationError) as exc:
                Customer(id="a" * 37)
        finally:
            domain.close()

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"]
        }

    def test_the_holding_domain_sets_the_cap(self, test_domain):
        """The active domain's identity settings leave the class's cap alone."""

        class Customer(Aggregate):
            name: str | None = None

        class Supplier(Aggregate):
            name: str | None = None

        integers = Domain(name="Integers", config={"identity_type": "integer"})
        try:
            integers.register(Customer)
            integers.init(traverse=False)
            test_domain.register(Supplier)
            test_domain.init(traverse=False)

            # ``test_domain`` is active, on the ``string`` identity type.
            assert Customer(id=10**40).id == 10**40

            with integers.domain_context(), pytest.raises(ValidationError) as exc:
                Supplier(id="a" * 37)
        finally:
            integers.close()

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"]
        }

    def test_the_error_carries_the_string_too_long_code(self, test_domain):
        class Customer(Aggregate):
            name: str | None = None

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Customer(id="a" * 37)

        assert exc.value.codes == ["string_too_long"]

    def test_a_long_id_and_an_invalid_value_object_raise_together(self, test_domain):
        class Address(ValueObject):
            city: str = field(max_length=5)

        class Customer(Aggregate):
            address: Address | None = None

        test_domain.register(Address)
        test_domain.register(Customer)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Customer(id="a" * 37, address="Hyderabad")

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"],
            "address": ["Input should be an instance of Address"],
        }

    def test_a_long_id_and_an_invalid_field_raise_together(self, test_domain):
        class Customer(Aggregate):
            age: int

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Customer(id="a" * 37, age="old")

        assert exc.value.messages["id"] == ["String should have at most 36 characters"]
        assert set(exc.value.messages) == {"id", "age"}
        assert exc.value.codes == ["string_too_long"]

    def test_an_identifier_its_field_refuses_reports_one_error(self, test_domain):
        def refuse(value):
            raise ValueError("is refused")

        class Customer(Aggregate):
            ref: str = auto(identifier=True, validators=[refuse])
            age: int

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Customer(ref="a" * 37, age="old")

        assert exc.value.messages["ref"] == ["is refused"]

    def test_a_rebuild_reports_only_the_invalid_field(self, test_domain):
        class Customer(Aggregate):
            age: int

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Customer.from_dict({"id": "a" * 40, "age": "old"}, rebuild=True)

        assert set(exc.value.messages) == {"age"}

    @pytest.mark.parametrize("give_root", [False, True])
    def test_an_apply_handler_reports_only_the_invalid_child_field(
        self, test_domain, give_root
    ):
        class ParcelAdded(Event, part_of="Route"):
            parcel_id: str

        class Route(Aggregate, event_sourced=True):
            parcels: list["Parcel"] = field(default_factory=list)

            @apply
            def added(self, event: ParcelAdded) -> None:
                root = {"_root": self} if give_root else {}
                self.parcels.append(Parcel(id=event.parcel_id, weight="heavy", **root))

        class Parcel(Entity, part_of=Route):
            weight: int

        for element in (Route, Parcel, ParcelAdded):
            test_domain.register(element)
        test_domain.init(traverse=False)

        route = Route._create_new()
        with pytest.raises(ValidationError) as exc:
            route.raise_(ParcelAdded(parcel_id="p" * 43))

        assert set(exc.value.messages) == {"weight"}

    def test_a_36_character_id_passes(self, test_domain):
        class Customer(Aggregate):
            name: str | None = None

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert Customer(id="a" * 36).id == "a" * 36

    @pytest.mark.parametrize("factory", [Auto, Identifier])
    @pytest.mark.parametrize("option", ["default", "default_factory"])
    def test_an_identifier_with_its_own_default_has_no_cap(
        self, test_domain, factory, option
    ):
        class Customer(Aggregate):
            ref = factory(identifier=True, **{option: lambda: "a" * 60})

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert Customer().ref == "a" * 60
        assert Customer(ref="b" * 37).ref == "b" * 37

    def test_a_stored_longer_id_still_loads(self, test_domain):
        """A row written before the cap, in a 255-character column, still loads."""

        class Customer(Aggregate):
            name: str | None = None

        test_domain.register(Customer)
        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Customer)
        repo.add(Customer.from_dict({"id": "a" * 40, "name": "Ada"}, rebuild=True))

        assert repo.get("a" * 40).name == "Ada"

    @pytest.mark.parametrize(
        "declaration",
        [
            {"ref": Auto(identifier=True)},
            {"ref": Identifier(identifier=True)},
            {"__annotations__": {"ref": str}, "ref": auto(identifier=True)},
        ],
        ids=["Auto", "Identifier", "auto"],
    )
    def test_a_37_character_value_raises_on_each_form(self, test_domain, declaration):
        Customer = type(
            "Customer", (Aggregate,), {"__module__": __name__, **declaration}
        )
        test_domain.register(Customer)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Customer(ref="a" * 37)

        assert exc.value.messages == {
            "ref": ["String should have at most 36 characters"]
        }

    def test_a_declared_max_length_lifts_the_cap(self, test_domain):
        class Customer(Aggregate):
            ref: str = auto(identifier=True, max_length=40)

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert Customer(ref="a" * 40).ref == "a" * 40

    def test_a_long_integer_id_raises_on_the_string_type(self, test_domain):
        class Customer(Aggregate):
            name: str | None = None

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Customer(id=10**40)

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"]
        }

    def test_a_minus_sign_counts_toward_the_36_characters(self, test_domain):
        class Customer(Aggregate):
            name: str | None = None

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert Customer(id=10**35).id is not None
        with pytest.raises(ValidationError) as exc:
            Customer(id=-(10**35))

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"]
        }

    def test_create_new_on_a_state_stored_aggregate_raises(self, test_domain):
        class Customer(Aggregate):
            name: str | None = None

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Customer._create_new(id="a" * 40)

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"]
        }

    def test_an_unrelated_aggregate_built_in_an_apply_handler_raises(self, test_domain):
        class Shipment(Aggregate):
            carrier: str | None = None

        class ShipmentPlanned(Event, part_of="Route"):
            shipment_id: str

        class Route(Aggregate, event_sourced=True):
            @apply
            def planned(self, event: ShipmentPlanned) -> None:
                Shipment(id=event.shipment_id)

        for element in (Shipment, Route, ShipmentPlanned):
            test_domain.register(element)
        test_domain.init(traverse=False)

        route = Route._create_new()
        with pytest.raises(ValidationError) as exc:
            route.raise_(ShipmentPlanned(shipment_id="s" * 43))

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"]
        }

    def test_an_aggregate_with_no_identifier_has_no_cap(self, test_domain):
        class Counter(Aggregate, auto_add_id_field=False):
            label: str

        test_domain.register(Counter)
        test_domain.init(traverse=False)

        assert Counter(label="a" * 60).label == "a" * 60

    def test_create_new_on_an_event_sourced_aggregate_raises(self, test_domain):
        class Ledger(Aggregate, event_sourced=True):
            name: str | None = None

        test_domain.register(Ledger)
        test_domain.init(traverse=False)

        with pytest.raises(ValidationError) as exc:
            Ledger._create_new(id="a" * 40)

        assert exc.value.messages == {
            "id": ["String should have at most 36 characters"]
        }

    def test_a_replayed_child_id_over_36_characters_loads(self, test_domain):
        """An event stored before the cap replays with the child id it carries."""
        test_domain.register(Basket)
        test_domain.register(Item)
        test_domain.register(BasketOpened)
        test_domain.register(ItemAdded)
        test_domain.init(traverse=False)

        basket = Basket._create_new()
        basket.raise_(BasketOpened(basket_id=str(basket.id)))
        basket.raise_(ItemAdded(item_id="i" * 43))
        rebuilt = Basket.from_events(basket._events)

        assert [item.id for item in rebuilt.items] == ["i" * 43]

    def test_a_child_id_over_36_characters_loads_from_a_snapshot(
        self, test_domain, caplog
    ):
        """A snapshot that raises is discarded for a replay, so the test reads the log too."""
        test_domain.register(Basket)
        test_domain.register(Item)
        test_domain.register(BasketOpened)
        test_domain.register(ItemAdded)
        test_domain.init(traverse=False)

        basket = Basket._create_new()
        basket.raise_(BasketOpened(basket_id=str(basket.id)))
        basket.raise_(ItemAdded(item_id="i" * 43))
        test_domain.repository_for(Basket).add(basket)
        assert test_domain.create_snapshot(Basket, str(basket.id)) is True

        loaded = test_domain.repository_for(Basket).get(str(basket.id))

        assert [item.id for item in loaded.items] == ["i" * 43]
        assert SNAPSHOT_EVENT_DISCARDED not in caplog.text

    def test_an_integer_identity_has_no_cap(self, test_domain):
        class Customer(Aggregate):
            name: str | None = None

        test_domain.config["identity_type"] = "integer"
        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert Customer(id=10**40).id == 10**40


class TestIndexKeyStrings:
    def test_an_unbounded_index_key_raises_at_init(self, test_domain):
        class Customer(Aggregate, indexes=[Index("name", name="ix_name")]):
            name: str | None = None

        test_domain.register(Customer)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "Index `ix_name` on Aggregate `Customer` names `name`" in message
        assert "field(max_length=...)" in message

    @pytest.mark.parametrize("annotation", [str, str | None], ids=["str", "optional"])
    def test_a_plain_mixin_annotation_raises(self, test_domain, annotation):
        class Coded:
            code: annotation

        class Coupon(Coded, Aggregate, indexes=[Index("code")]):
            pass

        test_domain.register(Coupon)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "Index `Index('code')` on Aggregate `Coupon` names `code`" in message
        assert "Declare it on `Coupon` with `field(max_length=...)`" in message

    def test_a_mixin_annotation_on_a_value_object_raises(self, test_domain):
        class Located:
            city: str

        class Address(Located, ValueObject):
            pass

        class Customer(Aggregate, indexes=[Index("address__city")]):
            address: Address | None = None

        test_domain.register(Address)
        test_domain.register(Customer)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "the value object field `Address.city`" in message
        assert "Declare it on `Address` with `field(max_length=...)`" in message

    def test_a_mixin_field_call_with_no_max_length_raises(self, test_domain):
        class Coded:
            code: str = field()

        class Coupon(Coded, Aggregate, indexes=[Index("code")]):
            pass

        test_domain.register(Coupon)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "Index `Index('code')` on Aggregate `Coupon` names `code`" in message
        assert "Declare the field with `field(max_length=...)`" in message

    def test_a_mixin_field_call_with_a_max_length_passes(self, test_domain):
        class Coded:
            code: str = field(max_length=20)

        class Coupon(Coded, Aggregate, indexes=[Index("code")]):
            pass

        test_domain.register(Coupon)
        test_domain.init(traverse=False)

        assert Coupon(code="SAVE10").code == "SAVE10"

    def test_a_unique_mixin_field_call_with_no_max_length_raises(self, test_domain):
        class Coded:
            code: str = field(unique=True)

        class Coupon(Coded, Aggregate):
            pass

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.register(Coupon)

        assert "Aggregate `Coupon` declares `code` as unique" in str(exc.value)

    def test_a_mixin_field_declared_again_with_a_max_length_passes(self, test_domain):
        class Coded:
            code: str

        class Coupon(Coded, Aggregate, indexes=[Index("code")]):
            code: str = field(max_length=20)

        test_domain.register(Coupon)
        test_domain.init(traverse=False)

        assert Coupon(code="SAVE10").code == "SAVE10"

    def test_a_projected_text_field_stays_outside_the_rule(self, test_domain):
        class Article(Aggregate):
            body: str | None = None

        ArticleCopy = _value_object_from_entity(Article)

        class Archive(Aggregate, indexes=[Index("article__body")]):
            article = ValueObjectField(ArticleCopy)

        test_domain.register(Article)
        test_domain.register(ArticleCopy)
        test_domain.register(Archive)

        test_domain.init(traverse=False)

        assert Archive(article=ArticleCopy(body="On types")).article.body == "On types"

    def test_a_composite_index_names_the_unbounded_field(self, test_domain):
        class Customer(Aggregate, indexes=[Index("city", "name")]):
            city: str | None = field(default=None, max_length=40)
            name: str | None = None

        test_domain.register(Customer)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "Index `Index('city', 'name')`" in message
        assert "names `name`" in message
        assert "`city`" not in message

    def test_an_unbounded_key_in_a_second_index_raises(self, test_domain):
        class Customer(
            Aggregate,
            indexes=[Index("city", name="ix_city"), Index("name", name="ix_name")],
        ):
            city: str | None = field(default=None, max_length=40)
            name: str | None = None

        test_domain.register(Customer)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "Index `ix_name` on Aggregate `Customer` names `name`" in str(exc.value)

    def test_an_unbounded_include_column_passes(self, test_domain):
        class Customer(
            Aggregate, indexes=[Index("city", include=["notes"], name="ix_city")]
        ):
            city: str | None = field(default=None, max_length=40)
            notes: str | None = None

        test_domain.register(Customer)

        test_domain.init(traverse=False)

    def test_a_value_object_attribute_names_the_value_object_field(self, test_domain):
        class Address(ValueObject):
            city: str | None = None

        class Customer(Aggregate, indexes=[Index("address__city", name="ix_city")]):
            address: Address | None = None

        test_domain.register(Address)
        test_domain.register(Customer)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "names `address__city`" in message
        assert "the value object field `Address.city`" in message

    def test_an_index_over_a_link_to_a_bounded_identifier_passes(self, test_domain):
        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=13)
            variants: list["Variant"] = field(via="product_sku", default_factory=list)

        class Variant(Entity, part_of=Product, indexes=[Index("product_sku")]):
            colour: str | None = field(max_length=20, default=None)

        test_domain.register(Product)
        test_domain.register(Variant)

        test_domain.init(traverse=False)

    def test_an_auto_identifier_key_passes_on_the_uuid_strategy(self, test_domain):
        class Customer(Aggregate, indexes=[Index("ref", "name")]):
            ref: str = auto(identifier=True)
            name: str | None = field(default=None, max_length=40)

        test_domain.register(Customer)

        test_domain.init(traverse=False)

    def test_an_unbounded_auto_key_names_auto(self, test_domain):
        class Customer(Aggregate, indexes=[Index("ref", name="ix_ref")]):
            ref: str = auto()

        test_domain.register(Customer)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "Index `ix_ref` on Aggregate `Customer` names `ref`" in message
        assert "`auto(max_length=...)`" in message

    def test_an_abstract_aggregate_index_passes(self, test_domain):
        @test_domain.aggregate(abstract=True, indexes=[Index("name", name="ix")])
        class Party:
            name: str | None = None

        test_domain.init(traverse=False)

    def test_a_string_field_with_no_length_stays_outside_the_rule(self, test_domain):
        class Customer(Aggregate, indexes=[Index("bio", name="ix_bio")]):
            bio = String(max_length=None)

        test_domain.register(Customer)

        test_domain.init(traverse=False)
