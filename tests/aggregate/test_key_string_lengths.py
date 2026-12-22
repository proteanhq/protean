"""A unique, identifier or index key ``str`` needs a ``max_length``, on the memory adapter."""

import pytest

from protean import Aggregate, Command, Entity, Event, Index, ValueObject
from protean.core.aggregate import BaseAggregate
from protean.exceptions import ConfigurationError, IncorrectUsageError, ValidationError
from protean.fields import HasMany, String, Text, auto, field
from protean.fields import ValueObject as ValueObjectField
from protean.utils import fqn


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

    def test_a_unique_str_with_a_max_length_passes(self, test_domain):
        class Coupon(Aggregate):
            code: str = field(unique=True, max_length=20)

        test_domain.register(Coupon)
        test_domain.init(traverse=False)

        assert Coupon(code="SAVE10").code == "SAVE10"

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
            bins: HasMany("Bin")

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
            bins: HasMany("Bin")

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

    def test_a_36_character_id_passes(self, test_domain):
        class Customer(Aggregate):
            name: str | None = None

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert Customer(id="a" * 36).id == "a" * 36

    def test_a_stored_longer_id_still_loads(self, test_domain):
        """A row written before the cap holds a 255-character column and still loads."""

        class Customer(Aggregate):
            name: str | None = None

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert Customer._rebuild_from_values(id="a" * 40).id == "a" * 40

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

    def test_an_unbounded_include_column_passes(self, test_domain):
        class Customer(
            Aggregate, indexes=[Index("city", include=["notes"], name="ix_city")]
        ):
            city: str | None = field(default=None, max_length=40)
            notes: str | None = None

        test_domain.register(Customer)
        test_domain.init(traverse=False)

        assert Customer.meta_.indexes[0].include == ("notes",)

    def test_a_value_object_attribute_names_the_value_object_field(self, test_domain):
        class Address(ValueObject):
            city: str | None = None

        class Customer(Aggregate, indexes=[Index("address_city", name="ix_city")]):
            address = ValueObjectField(Address)

        test_domain.register(Address)
        test_domain.register(Customer)
        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        message = str(exc.value)
        assert "names `address_city`" in message
        assert "the value object field `Address.city`" in message

    def test_an_index_over_a_link_to_a_bounded_identifier_passes(self, test_domain):
        class Product(Aggregate):
            sku: str = field(identifier=True, max_length=13)
            variants: HasMany("Variant")

        class Variant(Entity, part_of=Product, indexes=[Index("product_sku")]):
            colour: String(max_length=20)

        test_domain.register(Product)
        test_domain.register(Variant)

        test_domain.init(traverse=False)

    def test_a_string_field_with_no_length_stays_outside_the_rule(self, test_domain):
        class Customer(Aggregate, indexes=[Index("bio", name="ix_bio")]):
            bio = String(max_length=None)

        test_domain.register(Customer)

        test_domain.init(traverse=False)
