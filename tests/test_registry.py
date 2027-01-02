import logging
from datetime import datetime
from enum import Enum

import inflection
import pytest

from protean import Aggregate, Entity
from protean.domain.registry import _DomainRegistry, properties
from protean.exceptions import NotSupportedError
from protean.fields import field
from protean.utils import DomainObjects


class User(Aggregate):
    first_name: str | None = field(max_length=50, default=None)
    last_name: str | None = field(max_length=50, default=None)
    age: int | None = None
    role_id: str | None = None


class Role(Entity):
    name: str = field(max_length=15)
    created_on: datetime = field(default_factory=datetime.today)


class ConflictingUser(Aggregate):
    name: str | None = field(max_length=50, default=None)


class AnotherUser(Aggregate):
    name: str | None = field(max_length=50, default=None)


class FirstSameNameElement(Aggregate):
    field: str | None = None


class SecondSameNameElement(Aggregate):
    field: str | None = None


@pytest.fixture
def set_class_attribute():
    """Set an attribute such as ``__name__`` on a class, and restore it at teardown."""
    saved = []

    def setter(cls, name, value):
        saved.append((cls, name, getattr(cls, name)))
        setattr(cls, name, value)

    yield setter
    for cls, name, value in reversed(saved):
        setattr(cls, name, value)


def test_element_registration():
    register = _DomainRegistry()
    register.register_element(User)

    assert (
        "tests.test_registry.User" in register._elements[DomainObjects.AGGREGATE.value]
    )


def test_fetching_elements_from_registry():
    register = _DomainRegistry()
    register.register_element(User)

    assert "tests.test_registry.User" in register.aggregates


def test_changing_the_returned_properties_leaves_the_registry_as_it_was():
    changed = properties()
    changed.clear()

    assert properties()["aggregates"] == DomainObjects.AGGREGATE.value


def test_that_registry_exposes_properties():
    # The registry exposes a lowercased, underscored, pluralized property for
    # each element type
    names = [
        inflection.pluralize(inflection.underscore(element_type.value.lower()))
        for element_type in DomainObjects
    ]
    assert len(names) > 0

    registry = _DomainRegistry()
    registry.register_element(User)
    registry.register_element(Role)

    expected = {
        "aggregates": {"tests.test_registry.User"},
        "entities": {"tests.test_registry.Role"},
    }
    for name in names:
        assert hasattr(registry, name), f"Registry has no `{name}` property"
        assert set(getattr(registry, name)) == expected.get(name, set()), name


def test_that_registering_an_unknown_element_type_triggers_an_error():
    class DummyEnum(Enum):
        UNKNOWN = "UNKNOWN"

    class FooBar1:
        element_type = "FOOBAR"

    class FooBar2:
        element_type = DummyEnum.UNKNOWN

    class FooBar3:
        pass

    register = _DomainRegistry()

    with pytest.raises(NotSupportedError):
        register.register_element(FooBar1)

    with pytest.raises(NotSupportedError):
        register.register_element(FooBar2)

    with pytest.raises(NotSupportedError):
        register.register_element(FooBar3)


def test_that_re_registering_an_element_has_no_effect():
    register = _DomainRegistry()
    register.register_element(User)
    register.register_element(User)

    assert len(register._elements[DomainObjects.AGGREGATE.value]) == 1
    assert (
        "tests.test_registry.User" in register._elements[DomainObjects.AGGREGATE.value]
    )


def test_properties_method_returns_a_dictionary_of_all_protean_elements():
    assert properties() == {
        "aggregates": DomainObjects.AGGREGATE.value,
        "application_services": DomainObjects.APPLICATION_SERVICE.value,
        "command_handlers": DomainObjects.COMMAND_HANDLER.value,
        "commands": DomainObjects.COMMAND.value,
        "domain_services": DomainObjects.DOMAIN_SERVICE.value,
        "entities": DomainObjects.ENTITY.value,
        "event_handlers": DomainObjects.EVENT_HANDLER.value,
        "event_sourced_repositories": DomainObjects.EVENT_SOURCED_REPOSITORY.value,
        "events": DomainObjects.EVENT.value,
        "database_models": DomainObjects.DATABASE_MODEL.value,
        "process_managers": DomainObjects.PROCESS_MANAGER.value,
        "queries": DomainObjects.QUERY.value,
        "query_handlers": DomainObjects.QUERY_HANDLER.value,
        "repositories": DomainObjects.REPOSITORY.value,
        "subscribers": DomainObjects.SUBSCRIBER.value,
        "upcasters": DomainObjects.UPCASTER.value,
        "value_objects": DomainObjects.VALUE_OBJECT.value,
        "projections": DomainObjects.PROJECTION.value,
        "projectors": DomainObjects.PROJECTOR.value,
    }


def test_domain_registry_repr():
    register = _DomainRegistry()
    register.register_element(User)
    register.register_element(Role)

    assert repr(register) == (
        "<DomainRegistry: "
        "{'aggregates': [<class 'tests.test_registry.User'>], "
        "'entities': [<class 'tests.test_registry.Role'>]}>"
    )


def test_domain_record_repr():
    from protean.domain.registry import DomainRecord

    record = DomainRecord(
        name="User",
        qualname="tests.test_registry.User",
        class_type=DomainObjects.AGGREGATE.value,
        cls=User,
    )

    assert repr(record) == "<class User: tests.test_registry.User (AGGREGATE)>"


def test_elements_in_registry():
    register = _DomainRegistry()
    register.register_element(User)
    register.register_element(Role)

    assert len(register.elements) == 2
    assert register.elements == {
        "aggregates": [User],
        "entities": [Role],
    }


def test_domain_registry_elements_repr():
    register = _DomainRegistry()
    register.register_element(User)
    register.register_element(Role)

    assert repr(register.elements) == (
        "{'aggregates': [<class 'tests.test_registry.User'>], "
        "'entities': [<class 'tests.test_registry.Role'>]}"
    )


def test_domain_registry_is_serializable():
    import pickle

    register = _DomainRegistry()
    serialized = pickle.dumps(register)
    deserialized = pickle.loads(serialized)
    assert isinstance(deserialized, _DomainRegistry)
    assert deserialized.elements == {}

    register.register_element(User)
    register.register_element(Role)

    serialized = pickle.dumps(register)
    deserialized = pickle.loads(serialized)

    assert isinstance(deserialized, _DomainRegistry)
    assert len(deserialized.elements) == 2
    assert deserialized.elements == {
        "aggregates": [User],
        "entities": [Role],
    }


def test_internal_elements_are_not_exposed_in_public_properties():
    register = _DomainRegistry()

    register.register_element(User, internal=False)
    register.register_element(Role, internal=True)

    assert len(register.aggregates) == 1
    assert "tests.test_registry.User" in register.aggregates

    assert len(register.entities) == 0

    assert len(register._elements[DomainObjects.ENTITY.value]) == 1
    assert len(register._elements[DomainObjects.AGGREGATE.value]) == 1


def test_internal_elements_not_in_elements_property():
    register = _DomainRegistry()

    register.register_element(User, internal=False)
    register.register_element(Role, internal=True)

    elements = register.elements
    assert "aggregates" in elements
    assert len(elements["aggregates"]) == 1
    assert User in elements["aggregates"]

    assert "entities" not in elements


def test_public_elements_method():
    register = _DomainRegistry()

    register.register_element(User, internal=False)
    register.register_element(Role, internal=True)

    public_aggregates = register._public_elements(DomainObjects.AGGREGATE.value)
    assert len(public_aggregates) == 1
    assert "tests.test_registry.User" in public_aggregates

    public_entities = register._public_elements(DomainObjects.ENTITY.value)
    assert len(public_entities) == 0


def test_reset_method():
    register = _DomainRegistry()

    register.register_element(User)
    register.register_element(Role)

    assert len(register._elements[DomainObjects.AGGREGATE.value]) == 1
    assert len(register._elements[DomainObjects.ENTITY.value]) == 1
    assert len(register._elements_by_name) == 2

    register._reset()

    assert len(register._elements[DomainObjects.AGGREGATE.value]) == 0
    assert len(register._elements[DomainObjects.ENTITY.value]) == 0
    assert len(register._elements_by_name) == 0

    for element_type in DomainObjects:
        assert element_type.value in register._elements


def test_element_registration_with_same_name(caplog):
    register = _DomainRegistry()

    register.register_element(User)
    with caplog.at_level(logging.DEBUG, logger="protean.domain.registry"):
        register.register_element(User)

    assert len(register._elements[DomainObjects.AGGREGATE.value]) == 1
    assert len(register._elements_by_name["User"]) == 1
    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (
            logging.DEBUG,
            "Element tests.test_registry.User was already in the registry",
        )
    ]


def test_conflicting_duplicate_registration_replaces_with_warning(
    caplog, set_class_attribute
):
    register = _DomainRegistry()
    register.register_element(User)

    set_class_attribute(ConflictingUser, "__name__", User.__name__)
    set_class_attribute(ConflictingUser, "__qualname__", User.__qualname__)
    set_class_attribute(ConflictingUser, "__module__", User.__module__)

    with caplog.at_level(logging.WARNING, logger="protean.domain.registry"):
        register.register_element(ConflictingUser)

    assert "Replacing Element" in caplog.text

    record = register._elements[DomainObjects.AGGREGATE.value][
        "tests.test_registry.User"
    ]
    assert record.cls is ConflictingUser


@pytest.mark.parametrize(
    ("existing_generated", "new_generated", "level"),
    [
        (True, True, logging.DEBUG),
        (True, False, logging.WARNING),
        (False, True, logging.WARNING),
    ],
)
def test_a_replacement_warns_unless_the_framework_generated_both_classes(
    caplog, set_class_attribute, existing_generated, new_generated, level
):
    register = _DomainRegistry()
    register.register_element(User, auto_generated=existing_generated)

    set_class_attribute(ConflictingUser, "__name__", User.__name__)
    set_class_attribute(ConflictingUser, "__qualname__", User.__qualname__)
    set_class_attribute(ConflictingUser, "__module__", User.__module__)

    with caplog.at_level(logging.DEBUG, logger="protean.domain.registry"):
        register.register_element(ConflictingUser, auto_generated=new_generated)

    assert [(r.levelno, r.getMessage()) for r in caplog.records] == [
        (
            level,
            (
                "Replacing Element `tests.test_registry.User` in the registry "
                "with a different class object"
            ),
        )
    ]
    record = register._elements[DomainObjects.AGGREGATE.value][
        "tests.test_registry.User"
    ]
    assert record.cls is ConflictingUser


@pytest.mark.parametrize(
    ("generated", "levels"),
    [
        ((True, False, True), [logging.WARNING, logging.WARNING]),
        ((False, True, True), [logging.WARNING, logging.DEBUG]),
    ],
    ids=["generated, user, generated", "user, generated, generated"],
)
def test_a_replacement_takes_the_marks_of_the_new_class(caplog, generated, levels):
    def user_class() -> type[Aggregate]:
        class Shelf(Aggregate):
            label: str | None = None

        return Shelf

    register = _DomainRegistry()
    classes = [user_class() for _ in generated]

    with caplog.at_level(logging.DEBUG, logger="protean.domain.registry"):
        for cls, mark in zip(classes, generated, strict=True):
            register.register_element(cls, internal=mark, auto_generated=mark)
            (record,) = register._elements[DomainObjects.AGGREGATE.value].values()
            assert record.cls is cls
            assert (record.internal, record.auto_generated) == (mark, mark)

    assert [
        r.levelno for r in caplog.records if "Replacing Element" in r.getMessage()
    ] == levels


def test_domain_record_default_internal_value():
    from protean.domain.registry import DomainRecord

    record = DomainRecord(
        name="User",
        qualname="tests.test_registry.User",
        class_type=DomainObjects.AGGREGATE.value,
        cls=User,
    )

    assert record.internal is False


def test_property_creation_for_all_domain_object_types():
    register = _DomainRegistry()

    for name in properties():
        assert hasattr(register, name)
        prop_value = getattr(register, name)
        assert isinstance(prop_value, dict)


def test_elements_by_name_tracking(set_class_attribute):
    register = _DomainRegistry()

    register.register_element(User)
    assert len(register._elements_by_name["User"]) == 1

    set_class_attribute(AnotherUser, "__module__", "another.module")

    register.register_element(AnotherUser)

    user_elements = register._elements_by_name["User"]
    another_user_elements = register._elements_by_name["AnotherUser"]

    assert len(user_elements) == 1
    assert len(another_user_elements) == 1
    assert user_elements[0].qualname == "tests.test_registry.User"
    assert "another.module" in another_user_elements[0].qualname
    assert "AnotherUser" in another_user_elements[0].qualname


def test_multiple_elements_same_name_different_qualname(set_class_attribute):
    register = _DomainRegistry()

    set_class_attribute(FirstSameNameElement, "__name__", "SameName")
    set_class_attribute(SecondSameNameElement, "__name__", "SameName")
    set_class_attribute(FirstSameNameElement, "__module__", "module1")
    set_class_attribute(SecondSameNameElement, "__module__", "module2")

    register.register_element(FirstSameNameElement)
    assert len(register._elements_by_name["SameName"]) == 1

    register.register_element(SecondSameNameElement)
    assert len(register._elements_by_name["SameName"]) == 2

    same_name_elements = register._elements_by_name["SameName"]
    assert len(same_name_elements) == 2

    qualnames = [elem.qualname for elem in same_name_elements]
    assert any(
        "module1" in qname and "FirstSameNameElement" in qname for qname in qualnames
    )
    assert any(
        "module2" in qname and "SecondSameNameElement" in qname for qname in qualnames
    )
