from enum import Enum
from uuid import UUID, uuid4

import pytest

from protean import DatabaseModel, Projection
from protean.exceptions import (
    InvalidOperationError,
    NotSupportedError,
    ValidationError,
)
from protean.fields import auto, field
from protean.fields.resolved import ResolvedField
from protean.utils import _fully_qualified_name
from protean.utils.container import Options
from protean.utils.reflection import (
    _ID_FIELD_NAME,
    attributes,
    declared_fields,
    id_field,
)


class AbstractPerson(Projection, abstract=True):
    age: int = 5


class ConcretePerson(Projection):
    person_id: str = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)


class Person(Projection):
    person_id: str = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class PersonAutoSSN(Projection):
    ssn: str = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class PersonExplicitID(Projection):
    ssn: str = field(identifier=True, max_length=36)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class PersonWithoutIdField(Projection):
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class Adult(Person):
    pass


class NotAPerson(Projection):
    identifier: str = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class DbPerson(Projection):
    person_id: str = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class SqlPerson(Person):
    pass


class DbPersonModel(DatabaseModel, part_of=DbPerson, schema_name="peoples"):
    pass


class SqlPersonModel(DatabaseModel, part_of=SqlPerson, schema_name="people"):
    pass


class DifferentDbPerson(Person, database="non-default"):
    pass


class SqlDifferentDbPerson(Person, database="non-default-sql"):
    pass


class OrderedPerson(Projection, order_by=("first_name",)):
    person_id: str = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class OrderedPersonSubclass(Person, order_by=("last_name",)):
    pass


class Comment(Projection):
    comment_id: str = auto(identifier=True)
    content: str | None = field(max_length=500, default=None)


class PersonWithNoDatabaseAndCache(Projection, database=None, cache=None):
    person_id: str = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class PersonWithCache(Projection, cache="default"):
    person_id: str = auto(identifier=True)
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    age: int = 21


class BuildingStatus(Enum):
    WIP = "WIP"
    DONE = "DONE"


class Building(Projection):
    building_id: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    floors: int | None = None
    status: BuildingStatus | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(AbstractPerson, abstract=True)
    test_domain.register(Person)
    test_domain.register(PersonAutoSSN)
    test_domain.register(PersonExplicitID)
    test_domain.register(Adult)
    test_domain.register(NotAPerson)
    test_domain.register(DbPerson)
    test_domain.register(DbPersonModel)
    test_domain.register(SqlPerson)
    test_domain.register(SqlPersonModel)
    test_domain.register(DifferentDbPerson)
    test_domain.register(SqlDifferentDbPerson)
    test_domain.register(OrderedPerson)
    test_domain.register(OrderedPersonSubclass)
    test_domain.register(Building)
    test_domain.init(traverse=False)


def test_projection_cannot_be_instantiated(test_domain):
    with pytest.raises(NotSupportedError) as excinfo:
        Projection()

    assert "BaseProjection cannot be instantiated" in str(excinfo.value)


class TestProjectionRegistration:
    def test_manual_registration_of_projection(self, test_domain):
        test_domain.register(Comment)

        assert _fully_qualified_name(Comment) in test_domain.registry.projections

    def test_registration_of_a_class_form_projection(self, test_domain):
        """A projection declared with the class form registers by its full name."""
        test_domain.register(Comment)

        assert _fully_qualified_name(Comment) in test_domain.registry.projections

    def test_a_projection_without_an_identifier_gets_an_added_id(self, test_domain):
        test_domain.register(PersonWithoutIdField)
        test_domain.init(traverse=False)

        assert id_field(PersonWithoutIdField).field_name == "id"


class TestProperties:
    def test_conversion_of_projection_values_to_dict(self):
        person = Person(person_id="12", first_name="John", last_name="Doe")
        assert person.to_dict() == {
            "person_id": "12",
            "first_name": "John",
            "last_name": "Doe",
            "age": 21,
        }

    def test_repr_output_of_projection(self):
        person = Person(person_id="12", first_name="John")

        assert (
            str(person)
            == "Person object ({'person_id': '12', 'first_name': 'John', 'last_name': None, 'age': 21})"
        )
        assert (
            repr(person)
            == "<Person: Person object ({'person_id': '12', 'first_name': 'John', 'last_name': None, 'age': 21})>"
        )


class TestProjectionMeta:
    def test_projection_meta_attributes(self):
        assert hasattr(Person, "meta_")
        assert type(Person.meta_) is Options

        # A projection holds its persistence options itself and has no separate model.
        assert hasattr(Person.meta_, "abstract")
        assert hasattr(Person.meta_, "schema_name")
        assert hasattr(Person.meta_, "database")
        assert hasattr(Person.meta_, "cache")

        assert id_field(Person) is not None
        assert id_field(Person) == declared_fields(Person)["person_id"]

    def test_absence_of_entity_specific_attributes(self):
        assert hasattr(Person.meta_, "part_of") is False

    def test_projection_meta_has_declared_fields_on_construction(self):
        assert declared_fields(Person) is not None
        assert all(
            key in declared_fields(Person)
            for key in ["age", "first_name", "person_id", "last_name"]
        )

    def test_projection_declared_fields_hold_correct_field_types(self):
        assert isinstance(declared_fields(Person)["first_name"], ResolvedField)
        assert isinstance(declared_fields(Person)["last_name"], ResolvedField)
        assert isinstance(declared_fields(Person)["age"], ResolvedField)
        assert isinstance(declared_fields(Person)["person_id"], ResolvedField)
        assert declared_fields(Person)["person_id"].field_kind == "auto"

    def test_default_and_overridden_abstract_flag_in_meta(self):
        assert Person.meta_.abstract is False
        assert AbstractPerson.meta_.abstract is True

    def test_abstract_can_be_overridden_from_projection_abstract_class(self):
        assert hasattr(ConcretePerson.meta_, "abstract")
        assert ConcretePerson.meta_.abstract is False

    def test_a_database_model_leaves_the_derived_schema_name(self):
        assert Person.meta_.schema_name == "person"
        assert DbPersonModel.meta_.schema_name == "peoples"
        assert DbPerson.meta_.schema_name == "db_person"
        assert SqlPerson.meta_.schema_name == "sql_person"

    def test_default_and_overridden_provider_in_meta(self):
        assert Person.meta_.database == "default"
        assert DifferentDbPerson.meta_.database == "non-default"

    def test_provider_can_be_overridden_in_projection_subclass(self):
        assert hasattr(SqlDifferentDbPerson.meta_, "database")
        assert SqlDifferentDbPerson.meta_.database == "non-default-sql"

    def test_default_and_overridden_order_by_in_meta(self):
        assert Person.meta_.order_by == ()
        assert OrderedPerson.meta_.order_by == ("first_name",)

    def test_order_by_can_be_overridden_in_projection_subclass(self):
        assert hasattr(OrderedPersonSubclass.meta_, "order_by")
        assert OrderedPersonSubclass.meta_.order_by == ("last_name",)

    def test_a_subclass_derives_its_own_schema_name(self):
        assert Adult.meta_.schema_name == "adult"

    def test_error_when_neither_database_nor_cache_provider_is_specified(
        self, test_domain
    ):
        with pytest.raises(NotSupportedError):
            test_domain.register(PersonWithNoDatabaseAndCache)

    def test_that_specifying_cache_overrides_database_provider(self, test_domain):
        test_domain.register(PersonWithCache)

        assert PersonWithCache.meta_.database is None


class TestIdentity:
    def test_id_field_in_meta(self):
        assert hasattr(Person, _ID_FIELD_NAME)
        assert id_field(Person) is not None
        assert id_field(Person) == declared_fields(Person)["person_id"]

        assert isinstance(id_field(Person), ResolvedField)
        assert id_field(Person).field_kind == "auto"
        assert declared_fields(Person)["person_id"].identifier is True

    def test_id_field_recognition(self):
        assert "person_id" in declared_fields(Person)
        assert "person_id" in attributes(Person)

        assert isinstance(declared_fields(Person)["person_id"], ResolvedField)
        assert declared_fields(Person)["person_id"].field_kind == "auto"
        assert id_field(Person) == declared_fields(Person)["person_id"]
        assert declared_fields(Person)["person_id"].identifier is True

    def test_non_default_auto_id_field_construction(self):
        assert "id" not in declared_fields(PersonAutoSSN)
        assert "id" not in attributes(PersonAutoSSN)

        assert isinstance(declared_fields(PersonAutoSSN)["ssn"], ResolvedField)
        assert declared_fields(PersonAutoSSN)["ssn"].field_kind == "auto"
        assert id_field(PersonAutoSSN).field_name == "ssn"
        assert id_field(PersonAutoSSN) == declared_fields(PersonAutoSSN)["ssn"]
        assert declared_fields(PersonAutoSSN)["ssn"].identifier is True

    def test_non_default_explicit_id_field_construction(self, test_domain):
        assert "id" not in declared_fields(PersonExplicitID)
        assert "id" not in attributes(PersonExplicitID)

        assert isinstance(declared_fields(PersonExplicitID)["ssn"], ResolvedField)
        assert declared_fields(PersonExplicitID)["ssn"].identifier is True
        assert id_field(PersonExplicitID).field_name == "ssn"
        assert id_field(PersonExplicitID) == declared_fields(PersonExplicitID)["ssn"]

    def test_id_field_not_required_for_abstract_projections(self, test_domain):
        @test_domain.projection(abstract=True)
        class AbstractCustomer:
            age: int = 5

        assert id_field(AbstractCustomer) is None


class TestIdentityValues:
    def test_auto_generation_of_id_field_value(self):
        person = Person(first_name="John", last_name="Doe")
        assert UUID(str(person.person_id)).version == 4

    def test_assigning_explicit_id_during_initialization(self):
        person = Person(person_id=str(uuid4()), first_name="John", last_name="Doe")
        assert person.person_id is not None

    def test_that_ids_are_immutable(self):
        person = Person(person_id=str(uuid4()), first_name="John", last_name="Doe")

        with pytest.raises(InvalidOperationError):
            person.person_id = "13"

    def test_non_default_explicit_id_field_value(self):
        with pytest.raises(ValidationError):
            PersonExplicitID(first_name="John Doe")

        new_uuid = uuid4()
        role = PersonExplicitID(ssn=new_uuid, first_name="John")
        assert role is not None
        assert role.ssn == str(new_uuid)

    def test_that_explicit_id_can_be_supplied_to_auto_id_field(self):
        new_uuid = uuid4()
        person = PersonExplicitID(ssn=new_uuid, first_name="John")
        assert person.ssn is not None
        assert person.ssn == str(new_uuid)

    def test_that_abstract_projections_can_be_instantiated_without_id_field(self):
        with pytest.raises(NotSupportedError) as excinfo:
            AbstractPerson(first_name="John", last_name="Doe")

        assert (
            "AbstractPerson class has been marked abstract and cannot be instantiated"
            in str(excinfo.value)
        )


class TestEquivalence:
    def test_that_two_entities_with_same_id_are_treated_as_equal(self):
        person1 = Person(person_id="12345", first_name="John", last_name="Doe")
        person2 = Person(person_id="12346", first_name="John", last_name="Doe")

        assert person1 != person2
        assert person2 != person1

        # Same record even though attributes differ
        person3 = Person(person_id="12345", first_name="Jane", last_name="Smith")
        assert person1 == person3
        assert person3 == person1

    def test_that_two_entities_of_different_types_are_different_even_with_same_id(self):
        not_a_person = NotAPerson(
            identifier="12345", first_name="John", last_name="Doe"
        )
        person = Person(person_id="12345", first_name="John", last_name="Doe")

        assert not_a_person != person
        assert person != not_a_person

    def test_that_two_entities_of_inherited_types_are_different_even_with_same_id(self):
        adult = Adult(person_id="12345", first_name="John", last_name="Doe")
        person = Person(person_id="12345", first_name="John", last_name="Doe")

        assert adult != person
        assert person != adult

    def test_generated_aggregate_hash(self):
        hashed_id = hash("12345")

        person = Person(person_id="12345", first_name="John", last_name="Doe")
        assert hashed_id == hash(person)

    def test_that_two_aggregates_that_are_equal_have_equal_hash(self):
        person1 = Person(person_id="12345", first_name="John", last_name="Doe")
        person2 = Person(person_id="12345", first_name="John", last_name="Doe")

        assert hash(person1) == hash(person2)


class TestProjectionState:
    def test_that_projections_have_state(self):
        person = Person(person_id="12", first_name="John", last_name="Doe")
        assert person.state_ is not None
        assert person.state_.is_new is True
