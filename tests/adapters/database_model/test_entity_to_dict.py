# The ``from_entity()`` method of every adapter calls ``_entity_to_dict`` and
# has no conversion code of its own.

import enum
import uuid

import pytest

from protean import Aggregate, DatabaseModel, Entity, ValueObject
from protean.core.database_model import _entity_to_dict
from protean.fields import field


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=50, default=None)


class Order(Aggregate):
    customer_name: str = field(max_length=50)
    amount: int = 0
    items: list["OrderItem"] = field(default_factory=list)


class OrderItem(Entity, part_of=Order):
    product_name: str = field(max_length=100)
    quantity: int = 1


class PersonWithVO(Aggregate):
    name: str = field(max_length=50)
    address: Address | None = None


class UserWithStoredNames(Aggregate):
    name: str | None = field(max_length=50, default=None)
    age: int = 21


class UserWithStoredNamesModel(
    DatabaseModel, part_of=UserWithStoredNames, database_type="memory"
):
    name = "full_name"
    age = "years"


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


class Swatch(Aggregate):
    id: uuid.UUID = field(identifier=True, default_factory=uuid.uuid4)
    color: Color | None = None
    ref: uuid.UUID | None = None


class TestEntityToDictBasic:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem)
        test_domain.init(traverse=False)

    def test_simple_aggregate_extraction(self, test_domain):
        order = Order(customer_name="Alice", amount=100)
        model_cls = test_domain.repository_for(Order)._database_model
        result = model_cls._entity_to_dict(order)

        assert isinstance(result, dict)
        assert result["customer_name"] == "Alice"
        assert result["amount"] == 100
        assert "id" in result
        assert "_version" in result

    def test_module_level_function_matches_classmethod(self, test_domain):
        order = Order(customer_name="Bob", amount=50)
        model_cls = test_domain.repository_for(Order)._database_model

        via_classmethod = model_cls._entity_to_dict(order)
        via_function = _entity_to_dict(model_cls, order)

        assert via_classmethod == via_function


class TestEntityToDictWithValueObject:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(PersonWithVO)
        test_domain.init(traverse=False)

    def test_value_object_fields_are_flattened(self, test_domain):
        person = PersonWithVO(
            name="Charlie",
            address=Address(street="123 Main St", city="Springfield"),
        )
        model_cls = test_domain.repository_for(PersonWithVO)._database_model
        result = model_cls._entity_to_dict(person)

        assert result["name"] == "Charlie"
        assert result["address_street"] == "123 Main St"
        assert result["address_city"] == "Springfield"
        assert "address" not in result


class TestEntityToDictWithStoredNames:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(UserWithStoredNames)
        test_domain.register(UserWithStoredNamesModel)
        test_domain.init(traverse=False)

    def test_a_stored_name_is_the_key(self, test_domain):
        user = UserWithStoredNames(name="Dave", age=30)
        model_cls = test_domain.repository_for(UserWithStoredNames)._database_model
        result = model_cls._entity_to_dict(user)

        assert "full_name" in result
        assert "years" in result
        assert "name" not in result
        assert "age" not in result
        assert result["full_name"] == "Dave"
        assert result["years"] == 30


class TestEntityToDictWithReference:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Order)
        test_domain.register(OrderItem)
        test_domain.init(traverse=False)

    def test_child_entity_includes_reference_attribute(self, test_domain):
        order = Order(customer_name="Eve", amount=200)
        order.items.append(OrderItem(product_name="Widget", quantity=3))

        model_cls = test_domain.repository_for(OrderItem)._database_model
        item = order.items[0]
        result = model_cls._entity_to_dict(item)

        assert result["product_name"] == "Widget"
        assert result["quantity"] == 3
        assert "order_id" in result
        assert result["order_id"] == order.id


class TestEntityToDictEnumAndUuid:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(Swatch)
        test_domain.init(traverse=False)

    def test_gives_the_member_value_and_the_uuid_text(self, test_domain):
        ref = uuid.uuid4()
        swatch = Swatch(color=Color.RED, ref=ref)

        result = _entity_to_dict(
            test_domain.repository_for(Swatch)._database_model, swatch
        )

        assert result["color"] == "red"
        assert result["ref"] == str(ref)

    def test_the_identifier_entry_is_the_object_the_aggregate_holds(self, test_domain):
        swatch = Swatch(ref=uuid.uuid4())

        result = _entity_to_dict(
            test_domain.repository_for(Swatch)._database_model, swatch
        )

        assert type(swatch.id) is uuid.UUID
        assert result["id"] is swatch.id
