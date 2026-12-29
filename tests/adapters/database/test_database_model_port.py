"""What `DatabaseModelPort` requires of an adapter's database model class."""

import inspect
from abc import ABCMeta
from types import SimpleNamespace
from typing import Any, Protocol

import pytest

from protean import Aggregate, DatabaseModel
from protean.adapters.database.elasticsearch import ElasticsearchModel
from protean.adapters.database.memory import MemoryModel
from protean.adapters.database.sqlalchemy import SqlalchemyModel
from protean.fields import field
from protean.infra.dao_write import _stored_value
from protean.port.database import DatabaseModelPort

PORT_SIGNATURES = {
    "from_entity": ["entity"],
    "to_entity": ["item"],
    "to_records": ["items", "fields"],
    "stored_names": [],
}


def test_the_port_declares_the_four_class_methods():
    assert DatabaseModelPort.__abstractmethods__ == frozenset(PORT_SIGNATURES)


@pytest.mark.parametrize("member", sorted(PORT_SIGNATURES))
def test_each_member_is_a_class_method_with_the_contract_parameters(member):
    assert isinstance(vars(DatabaseModelPort)[member], classmethod)

    parameters = list(inspect.signature(getattr(DatabaseModelPort, member)).parameters)
    assert parameters == PORT_SIGNATURES[member]


class TestMemoryModel:
    def test_subclasses_the_port_after_the_base_database_model(self):
        """`DatabaseModel` comes first, so Python finds its `to_entity` and `to_records` first.

        The port's abstract stubs return `None`.
        """
        assert MemoryModel.__bases__ == (DatabaseModel, DatabaseModelPort)

    def test_implements_every_port_member(self):
        assert MemoryModel.__abstractmethods__ == frozenset()


@pytest.mark.parametrize("model_cls", [SqlalchemyModel, ElasticsearchModel])
def test_a_model_with_a_library_metaclass_cannot_subclass_the_port(model_cls):
    with pytest.raises(TypeError, match="metaclass conflict"):
        type("ConflictingModel", (model_cls, DatabaseModelPort), {})


class Person(Aggregate):
    name: str | None = field(max_length=50, default=None)


class PersonModel(DatabaseModel, part_of=Person):
    @classmethod
    def from_entity(cls, entity: Any) -> Any:
        return cls._entity_to_dict(entity)


class UnrelatedMeta(ABCMeta):
    pass


class PersonModelWithUnrelatedMetaclass(
    DatabaseModel, metaclass=UnrelatedMeta, part_of=Person
):
    @classmethod
    def from_entity(cls, entity: Any) -> Any:
        return cls._entity_to_dict(entity)


class ProtocolDerivedMeta(type(Protocol)):
    pass


class PersonModelWithProtocolDerivedMetaclass(
    DatabaseModel, metaclass=ProtocolDerivedMeta, part_of=Person
):
    @classmethod
    def from_entity(cls, entity: Any) -> Any:
        return cls._entity_to_dict(entity)


def _register_person_model(domain: Any, model_cls: type) -> None:
    domain.register(Person)
    domain.register(model_cls)
    domain.init(traverse=False)


class TestDecoratedMemoryModel:
    def test_round_trips_an_entity(self, test_domain):
        _register_person_model(test_domain, PersonModel)

        model_cls = test_domain.repository_for(Person)._database_model
        assert DatabaseModelPort in model_cls.__mro__

        person = Person(name="John")
        restored = model_cls.to_entity(model_cls.from_entity(person))

        assert restored.id == person.id
        assert restored.name == "John"

    def test_lives_in_the_memory_adapter_module(self, test_domain):
        _register_person_model(test_domain, PersonModel)

        model_cls = test_domain.repository_for(Person)._database_model
        assert model_cls.__module__ == "protean.adapters.database.memory"

    def test_a_built_model_lives_in_the_memory_adapter_module(self, test_domain):
        test_domain.register(Person)
        test_domain.init(traverse=False)

        model_cls = test_domain.repository_for(Person)._database_model
        assert model_cls.__name__ == "PersonModel"
        assert model_cls.__module__ == "protean.adapters.database.memory"

    def test_a_user_model_with_an_unrelated_metaclass_builds(self, test_domain):
        _register_person_model(test_domain, PersonModelWithUnrelatedMetaclass)

        model_cls = test_domain.repository_for(Person)._database_model
        assert issubclass(model_cls, MemoryModel)
        assert isinstance(model_cls, UnrelatedMeta)
        assert isinstance(model_cls, type(Protocol))

        person = Person(name="John")
        restored = model_cls.to_entity(model_cls.from_entity(person))
        assert restored.name == "John"

    def test_a_user_model_with_a_protocol_derived_metaclass_builds(self, test_domain):
        _register_person_model(test_domain, PersonModelWithProtocolDerivedMetaclass)

        model_cls = test_domain.repository_for(Person)._database_model
        assert issubclass(model_cls, MemoryModel)
        assert type(model_cls) is ProtocolDerivedMeta


class _AttributeModel: ...


class TestStoredValue:
    def test_the_default_reads_through_the_models_get_value(self):
        assert _stored_value(MemoryModel, {"name": "John"}, "name") == "John"

    def test_the_default_reads_an_attribute_without_get_value(self):
        record = SimpleNamespace(name="John")
        assert _stored_value(_AttributeModel, record, "name") == "John"

    def test_the_memory_dao_reads_a_dict_key(self, test_domain):
        test_domain.register(Person)
        test_domain.init(traverse=False)
        dao = test_domain.repository_for(Person)._dao

        assert _stored_value(dao.database_model_cls, {"name": "John"}, "name") == "John"
