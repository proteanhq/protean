import pytest

from protean.core.database_model import BaseDatabaseModel
from protean.fields.resolved import ResolvedField
from protean.utils.container import Options
from protean.utils.reflection import attributes, declared_fields

from .elements import (
    AbstractPerson,
    Account,
    Adult,
    ConcretePerson,
    DbPerson,
    Person,
    PersonAutoSSN,
    Relative,
    SqlPerson,
)


class SqlPersonModel(BaseDatabaseModel):
    pass


class DbPersonModel(BaseDatabaseModel):
    pass


class AdultModel(BaseDatabaseModel):
    pass


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Account)
    test_domain.register(AbstractPerson, abstract=True)
    test_domain.register(ConcretePerson, part_of=Account)
    test_domain.register(Person, part_of=Account)
    test_domain.register(PersonAutoSSN, part_of=Account)
    test_domain.register(Relative, part_of=Account)
    test_domain.register(SqlPerson, part_of=Account)
    test_domain.register(SqlPersonModel, part_of=SqlPerson, schema_name="people")
    test_domain.register(DbPerson, part_of=Account)
    test_domain.register(DbPersonModel, part_of=DbPerson, schema_name="pepes")
    test_domain.register(Adult, part_of=Account)
    test_domain.register(AdultModel, part_of=Adult, schema_name="adults")
    test_domain.init(traverse=False)


class TestEntityMeta:
    def test_entity_meta_structure(self):
        assert hasattr(Person, "meta_")
        assert type(Person.meta_) is Options

        assert hasattr(Person.meta_, "abstract")
        assert hasattr(Person.meta_, "schema_name")
        assert hasattr(Person.meta_, "database")

        assert hasattr(Person.meta_, "part_of")

    def test_entity_meta_has_declared_fields_on_construction(self):
        assert declared_fields(Person) is not None
        assert all(
            key in declared_fields(Person)
            for key in ["age", "first_name", "id", "last_name"]
        )

    def test_entity_declared_fields_hold_correct_field_types(self):
        assert isinstance(declared_fields(Person)["first_name"], ResolvedField)
        assert isinstance(declared_fields(Person)["last_name"], ResolvedField)
        assert isinstance(declared_fields(Person)["age"], ResolvedField)
        assert isinstance(declared_fields(Person)["id"], ResolvedField)
        assert declared_fields(Person)["id"].identifier is True

    def test_default_and_overridden_abstract_flags(self):
        assert Person.meta_.abstract is False

        assert AbstractPerson.meta_.abstract is True

        assert hasattr(ConcretePerson.meta_, "abstract")
        assert ConcretePerson.meta_.abstract is False

    def test_default_and_overridden_schema_name_in_meta(self):
        assert Person.meta_.schema_name == "person"
        assert DbPersonModel.meta_.schema_name == "pepes"

    def test_schema_name_can_be_overridden_in_entity_subclass(self):
        assert hasattr(SqlPersonModel.meta_, "schema_name")
        assert SqlPersonModel.meta_.schema_name == "people"

    def test_that_schema_is_not_inherited(self):
        assert Person.meta_.schema_name != Adult.meta_.schema_name

    def test_entity_meta_has_attributes_on_construction(self):
        assert list(attributes(Person).keys()) == [
            "first_name",
            "last_name",
            "age",
            "id",
            "account_id",
        ]
        assert list(attributes(PersonAutoSSN).keys()) == [
            "ssn",
            "first_name",
            "last_name",
            "age",
            "account_id",
        ]
        # ``relative_of`` is left out of the attributes.
        assert list(attributes(Relative).keys()) == [
            "first_name",
            "last_name",
            "age",
            "id",
            "account_id",
        ]

    def test_meta_equality(self):
        assert Person.meta_ != PersonAutoSSN.meta_
