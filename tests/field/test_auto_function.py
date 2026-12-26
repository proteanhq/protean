import uuid
from typing import Annotated

import pytest
from pydantic import TypeAdapter

from protean import (
    Aggregate,
    Command,
    Entity,
    Event,
    ProcessManager,
    Projection,
    Query,
    ValueObject,
)
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    ValidationError,
)
from protean.fields import Auto, String, auto, field
from protean.utils.reflection import fields


def make_key() -> str:
    return "KEY-1"


class AutoAggregate(Aggregate):
    key: str = auto()


class AutoEntity(Entity, part_of=AutoAggregate):
    key: str = auto()


class AutoCommand(Command, part_of=AutoAggregate):
    key: str = auto()


class AutoEvent(Event, part_of=AutoAggregate):
    key: str = auto()


class AutoProjection(Projection):
    name: str = field(identifier=True, max_length=50)
    key: str = auto()


class AutoQuery(Query, part_of=AutoProjection):
    key: str = auto()


class AutoProcessManager(ProcessManager):
    key: str = auto()


def test_auto_generates_an_identifier_from_default_domain_settings(test_domain):
    class Customer(Aggregate):
        customer_id: str = auto(identifier=True)

    test_domain.register(Customer)
    customer = Customer()

    assert isinstance(customer.customer_id, str)
    assert uuid.UUID(customer.customer_id).version == 4


def test_auto_keeps_a_caller_supplied_identifier(test_domain):
    class Customer(Aggregate):
        customer_id: str = auto(identifier=True)

    test_domain.register(Customer)

    assert Customer(customer_id="C-1").customer_id == "C-1"


def test_auto_reads_the_domain_function_on_and_off_the_identifier(test_domain):
    class Customer(Aggregate):
        customer_id: str = auto(identifier=True, max_length=20)
        account_key: str = auto()

    test_domain.config["identity_strategy"] = "function"
    test_domain._identity_function = lambda: "DOMAIN-1"
    test_domain.register(Customer)
    test_domain.init(traverse=False)

    customer = Customer()

    assert customer.customer_id == "DOMAIN-1"
    assert customer.account_key == "DOMAIN-1"


def test_auto_generates_an_integer_on_an_integer_domain(test_domain):
    class Customer(Aggregate):
        customer_id: int = auto(identifier=True)

    test_domain.config["identity_type"] = "integer"
    test_domain.register(Customer)
    test_domain.init(traverse=False)

    assert isinstance(Customer().customer_id, int)


def test_auto_validates_uuid_and_string_annotations_on_a_uuid_domain(test_domain):
    class Customer(Aggregate):
        customer_id: uuid.UUID = auto(identifier=True)
        account_key: str = auto()

    test_domain.config["identity_type"] = "uuid"
    test_domain.register(Customer)
    test_domain.init(traverse=False)

    customer = Customer()

    assert isinstance(customer.customer_id, uuid.UUID)
    assert isinstance(customer.account_key, str)
    assert uuid.UUID(customer.account_key).version == 4


def test_auto_surrogate_keys_differ_and_are_not_unique_by_default(test_domain):
    class Account(Aggregate):
        email = String(identifier=True, max_length=254)
        account_key: str = auto()

    test_domain.register(Account)
    first = Account(email="first@example.com")
    second = Account(email="second@example.com")

    assert first.account_key != second.account_key
    assert fields(Account)["account_key"].unique is False


def test_auto_passes_unique_through(test_domain):
    class Account(Aggregate):
        account_key: str = auto(unique=True)

    assert fields(Account)["account_key"].unique is True


def test_auto_generates_a_value_for_an_init_false_field(test_domain):
    class Customer(Aggregate):
        key: str = auto(init=False)

    test_domain.register(Customer)

    assert uuid.UUID(Customer().key).version == 4
    with pytest.raises(TypeError, match="init=False"):
        Customer(key="C-1")


@pytest.mark.parametrize("options", [{"default": "x"}, {"default_factory": make_key}])
def test_auto_refuses_a_custom_default(test_domain, options):
    with pytest.raises(TypeError) as exc:

        class Customer(Aggregate):
            key: str = auto(**options)

    assert "field(default_factory=...)" in str(exc.value)


@pytest.mark.parametrize(
    "options",
    [
        {"increment": True},
        {"identity_strategy": "function"},
        {"identity_function": make_key},
        {"identity_type": "integer"},
    ],
)
def test_auto_refuses_legacy_identity_keywords(test_domain, options):
    with pytest.raises(TypeError):

        class Customer(Aggregate):
            key: str = auto(**options)


def test_auto_reuses_field_option_fit_checks(test_domain):
    with pytest.raises(IncorrectUsageError) as field_error:

        class Customer(Aggregate):
            key: str = field(precision=3)

    with pytest.raises(IncorrectUsageError) as auto_error:

        class Customer(Aggregate):
            key: str = auto(precision=3)

    assert str(auto_error.value) == str(field_error.value)


def test_auto_accepts_a_pattern_on_a_str_annotation(test_domain):
    class Customer(Aggregate):
        key: str = auto(pattern=r"[A-Z]-[0-9]+")

    test_domain.register(Customer)
    assert fields(Customer)["key"].pattern == r"[A-Z]-[0-9]+"
    assert Customer(key="C-1").key == "C-1"
    with pytest.raises(ValidationError) as exc:
        Customer(key="c-1")
    assert "key" in exc.value.messages


def test_auto_requires_an_annotation(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:

        class Customer(Aggregate):
            customer_id = auto(identifier=True)

    assert "customer_id" in str(exc.value)


def test_auto_refuses_an_optional_annotation(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:

        class Customer(Aggregate):
            account_key: str | None = auto()

    assert "account_key" in str(exc.value)


@pytest.mark.parametrize(
    "element_cls,values,prerequisites",
    [
        (AutoAggregate, {}, ()),
        (AutoEntity, {}, (AutoAggregate,)),
        (AutoCommand, {}, (AutoAggregate,)),
        (AutoEvent, {}, (AutoAggregate,)),
        (AutoProjection, {"name": "customers"}, ()),
        (AutoQuery, {}, (AutoProjection,)),
        (AutoProcessManager, {}, ()),
    ],
)
def test_auto_generates_a_surrogate_key_on_every_fielded_element_kind(
    test_domain, element_cls, values, prerequisites
):
    for prerequisite in prerequisites:
        test_domain.register(prerequisite)
    test_domain.register(element_cls)
    if element_cls in (AutoCommand, AutoEvent):
        test_domain.init(traverse=False)
    element = element_cls(**values)

    assert isinstance(element.key, str)
    assert uuid.UUID(element.key).version == 4


def test_auto_is_refused_on_a_value_object(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:

        class AccountKey(ValueObject):
            key: str = auto()

    assert "key" in str(exc.value)


def test_legacy_auto_remains_valid_on_a_value_object(test_domain):
    class AccountKey(ValueObject):
        key = Auto()

    assert isinstance(AccountKey().key, str)


def test_auto_inside_a_shared_type_is_refused(test_domain):
    type Key = Annotated[str, auto()]

    with pytest.raises(IncorrectUsageError) as exc:

        class Customer(Aggregate):
            key: Key

    assert "auto()" in str(exc.value)
    assert "field" in str(exc.value)


def test_auto_inside_a_field_annotation_is_refused(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:

        class Customer(Aggregate):
            key: Annotated[str, auto()]

    assert "auto()" in str(exc.value)
    assert "field" in str(exc.value)


def test_auto_pydantic_guard_names_the_factory(test_domain):
    with pytest.raises(IncorrectUsageError) as exc:
        TypeAdapter(Annotated[str, auto()])

    assert "auto()" in str(exc.value)
    assert "field" in str(exc.value)


def test_auto_validates_a_generated_value_against_its_annotation(test_domain):
    class Customer(Aggregate):
        key: str = auto(identifier=True, max_length=20)

    test_domain.config["identity_strategy"] = "function"
    test_domain._identity_function = lambda: 42
    test_domain.register(Customer)
    test_domain.init(traverse=False)

    with pytest.raises(ValidationError) as exc:
        Customer()

    assert "key" in exc.value.messages


def test_auto_validates_a_caller_value_against_its_annotation(test_domain):
    class Customer(Aggregate):
        key: str = auto(identifier=True)

    with pytest.raises(ValidationError) as exc:
        Customer(key=7)

    assert "key" in exc.value.messages


@pytest.mark.parametrize("annotation", [bool, float, list[str]])
def test_init_refuses_an_abstract_auto_field_of_no_identity_type(
    test_domain, annotation
):
    class Base(Aggregate):
        key: annotation = auto()

    test_domain.register(Base, abstract=True)
    with pytest.raises(ConfigurationError) as exc:
        test_domain.init(traverse=False)

    message = str(exc.value)
    assert "`Base.key` uses `auto()`" in message
    assert "Use `str`, `int` or `UUID`" in message


@pytest.mark.parametrize("annotation", [str, int, uuid.UUID])
def test_an_abstract_auto_field_may_have_any_identity_type(test_domain, annotation):
    class Base(Aggregate):
        key: annotation = auto()

    test_domain.register(Base, abstract=True)
    test_domain.init(traverse=False)

    assert fields(Base)["key"]._python_type is annotation
