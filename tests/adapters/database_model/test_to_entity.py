import pytest

from protean import Aggregate, DatabaseModel, ValueObject
from protean.fields import field


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=50, default=None)


class PersonSimple(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21


class PersonWithVO(Aggregate):
    name: str = field(max_length=50)
    address: Address | None = None


class PersonWithStoredNameInVO(Aggregate):
    name: str = field(max_length=50)
    address: Address | None = None


class PersonWithStoredNameInVOModel(
    DatabaseModel, part_of=PersonWithStoredNameInVO, database_type="memory"
):
    address_street = "strt"


class PersonWithStoredNames(Aggregate):
    name: str | None = field(max_length=50, default=None)
    age: int = 21


class PersonWithStoredNamesModel(
    DatabaseModel, part_of=PersonWithStoredNames, database_type="memory"
):
    name = "full_name"
    age = "years"


class TestBaseToEntity:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(PersonSimple)
        test_domain.init(traverse=False)

    def test_roundtrip_entity_to_model_and_back(self, test_domain):
        person = PersonSimple(first_name="Alice", last_name="Smith", age=30)
        model_cls = test_domain.repository_for(PersonSimple)._database_model
        model_obj = model_cls.from_entity(person)
        restored = model_cls.to_entity(model_obj)

        assert restored.first_name == "Alice"
        assert restored.last_name == "Smith"
        assert restored.age == 30
        assert restored.id == person.id

    def test_to_entity_preserves_identity(self, test_domain):
        person = PersonSimple(first_name="Bob", last_name="Jones", age=25)
        model_cls = test_domain.repository_for(PersonSimple)._database_model
        model_obj = model_cls.from_entity(person)
        restored = model_cls.to_entity(model_obj)

        assert restored.id == person.id


class TestToEntityWithValueObject:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(PersonWithVO)
        test_domain.init(traverse=False)

    def test_value_object_roundtrip(self, test_domain):
        person = PersonWithVO(
            name="Charlie",
            address=Address(street="123 Main St", city="Springfield"),
        )
        model_cls = test_domain.repository_for(PersonWithVO)._database_model
        model_obj = model_cls.from_entity(person)
        restored = model_cls.to_entity(model_obj)

        assert restored.name == "Charlie"
        assert restored.address.street == "123 Main St"
        assert restored.address.city == "Springfield"

    def test_none_value_object_roundtrip(self, test_domain):
        person = PersonWithVO(name="Dave")
        model_cls = test_domain.repository_for(PersonWithVO)._database_model
        model_obj = model_cls.from_entity(person)
        restored = model_cls.to_entity(model_obj)

        assert restored.name == "Dave"
        assert restored.address is None


class TestToEntityWithStoredNames:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(PersonWithStoredNames)
        test_domain.register(PersonWithStoredNamesModel)
        test_domain.init(traverse=False)

    def test_stored_names_roundtrip(self, test_domain):
        person = PersonWithStoredNames(name="Eve", age=35)
        model_cls = test_domain.repository_for(PersonWithStoredNames)._database_model
        model_obj = model_cls.from_entity(person)
        restored = model_cls.to_entity(model_obj)

        assert restored.name == "Eve"
        assert restored.age == 35


class TestToEntityWithStoredNameInValueObject:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(PersonWithStoredNameInVO)
        test_domain.register(PersonWithStoredNameInVOModel)
        test_domain.init(traverse=False)

    def test_value_object_field_with_a_stored_name_roundtrip(self, test_domain):
        person = PersonWithStoredNameInVO(name="Frank", address=Address(street="Main"))
        model_cls = test_domain.repository_for(PersonWithStoredNameInVO)._database_model

        assert model_cls._entity_to_dict(person)["strt"] == "Main"

        restored = model_cls.to_entity(model_cls.from_entity(person))

        assert restored.address == Address(street="Main")


class TestMemoryGetValueOverride:
    @pytest.fixture(autouse=True)
    def register_elements(self, test_domain):
        test_domain.register(PersonSimple)
        test_domain.init(traverse=False)

    def test_memory_model_get_value_uses_dict_access(self, test_domain):
        from protean.adapters.database.memory import MemoryModel

        model_cls = test_domain.repository_for(PersonSimple)._database_model
        assert issubclass(model_cls, MemoryModel)

        person = PersonSimple(first_name="Frank", last_name="Brown", age=40)
        record = model_cls.from_entity(person)
        assert isinstance(record, dict)

        assert model_cls._get_value(record, "first_name") == "Frank"
        assert model_cls._get_value(record, "age") == 40

    def test_memory_model_to_entity_uses_base_implementation(self, test_domain):
        from protean.adapters.database.memory import MemoryModel

        assert "to_entity" not in MemoryModel.__dict__
        assert hasattr(MemoryModel, "to_entity")


class TestSqlalchemyGetValueDefault:
    def test_sqlalchemy_model_does_not_override_to_entity(self):
        from protean.adapters.database.sqlalchemy import SqlalchemyModel

        assert "to_entity" not in SqlalchemyModel.__dict__
        assert hasattr(SqlalchemyModel, "to_entity")
