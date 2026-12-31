"""A class statement declares each element, and ``register()`` takes only the class."""

import importlib

import pytest

import protean
from protean import Aggregate, Domain, Entity, Event
from protean.exceptions import NotSupportedError
from protean.ir.diagnostics import DiagnosticCode
from protean.utils import DomainObjects
from protean.utils.container import OptionsMixin
from protean.utils.reflection import declared_fields, id_field
from tests.support.user_named_elements import Entity as UserEntity
from tests.support.user_named_elements import Event as UserEvent
from tests.support.user_named_elements import Parcel

pytestmark = pytest.mark.no_test_domain


class Order(Aggregate):
    customer: str | None = None


class Item(Entity, part_of=Order):
    sku: str | None = None


@pytest.fixture
def domain():
    domain = Domain(name="Ordering")
    yield domain
    domain.close()


@pytest.mark.parametrize(
    "name",
    [
        "aggregate",
        "application_service",
        "command",
        "command_handler",
        "database_model",
        "domain_service",
        "entity",
        "event",
        "event_handler",
        "process_manager",
        "projection",
        "projector",
        "query",
        "query_handler",
        "register_database_model",
        "repository",
        "subscriber",
        "upcaster",
        "value_object",
    ],
)
def test_the_domain_has_no_decorator_for_an_element_kind(domain, name):
    assert not hasattr(Domain, name)
    with pytest.raises(AttributeError, match=name):
        getattr(domain, name)


@pytest.mark.parametrize(
    "option",
    [{"part_of": Order}, {"internal": True}, {"auto_generated": True}],
    ids=lambda option: next(iter(option)),
)
def test_register_refuses_an_option(domain, option):
    with pytest.raises(TypeError, match=f"argument '{next(iter(option))}'"):
        domain.register(Item, **option)

    assert not domain.registry.entities


def test_register_refuses_a_second_positional_argument(domain):
    with pytest.raises(TypeError, match="positional argument"):
        domain.register(Order, True)

    assert not domain.registry.aggregates


def test_register_returns_the_class_it_registers(domain):
    assert domain.register(Order) is Order
    assert [record.cls for record in domain.registry.aggregates.values()] == [Order]


def test_register_refuses_a_plain_class_with_an_element_type(domain):
    class Customer:
        element_type = DomainObjects.AGGREGATE

    with pytest.raises(NotSupportedError, match="`Customer` is not a valid element"):
        domain.register(Customer)

    assert "meta_" not in vars(Customer)
    assert not domain.registry.aggregates


def test_register_refuses_an_element_type_of_another_kind(domain):
    class OrderPlaced(Event, part_of=Order):
        element_type = DomainObjects.COMMAND

    with pytest.raises(
        NotSupportedError, match="needs the base class `Command`"
    ) as exc:
        domain.register(OrderPlaced)

    assert exc.value.code == DiagnosticCode.UNSUPPORTED_ELEMENT_CLASS
    assert not domain.registry.commands
    assert not domain.registry.events


def test_a_class_statement_with_a_domain_refuses_an_element_type_of_another_kind(
    domain,
):
    with pytest.raises(NotSupportedError) as exc:

        class OrderPlaced(Event, part_of=Order, domain=domain):
            element_type = DomainObjects.COMMAND

    assert exc.value.code == DiagnosticCode.UNSUPPORTED_ELEMENT_CLASS
    assert not domain.registry.commands


def test_init_refuses_an_element_type_of_another_kind(tmp_path, monkeypatch):
    package = tmp_path / "mislabelled_shop"
    package.mkdir()
    (package / "__init__.py").write_text("", encoding="utf-8")
    (package / "domain.py").write_text(
        "from protean import Domain\n\ndomain = Domain(name='Shop')\n",
        encoding="utf-8",
    )
    (package / "orders.py").write_text(
        "from protean import Event\n"
        "from protean.utils import DomainObjects\n\n\n"
        "class OrderPlaced(Event):\n"
        "    element_type = DomainObjects.COMMAND\n",
        encoding="utf-8",
    )
    monkeypatch.syspath_prepend(tmp_path)
    domain = importlib.import_module("mislabelled_shop.domain").domain

    try:
        with pytest.raises(NotSupportedError) as exc:
            domain.init()
    finally:
        domain.close()

    assert exc.value.code == DiagnosticCode.UNSUPPORTED_ELEMENT_CLASS


def test_register_refuses_a_class_directly_on_the_options_mixin(domain):
    class Customer(OptionsMixin):
        element_type = DomainObjects.AGGREGATE

    with pytest.raises(NotSupportedError, match="needs the base class `Aggregate`"):
        domain.register(Customer)

    assert not domain.registry.aggregates


class TestAUserClassWithTheNameOfItsBase:
    def test_an_aggregate_gets_the_added_id(self):
        class Aggregate(protean.Aggregate):
            name: str | None = None

        assert id_field(Aggregate).field_name == "id"

    def test_an_entity_gets_the_added_id(self):
        class Entity(protean.Entity):
            name: str | None = None

        assert id_field(Entity).field_name == "id"

    @pytest.mark.parametrize("base", [Aggregate, Entity])
    def test_the_framework_base_has_no_id(self, base):
        assert "id" not in base.model_fields

    def test_a_field_type_resolves_to_the_user_class(self, domain):
        for element in (Parcel, UserEntity, UserEvent):
            domain.register(element)
        domain.init(traverse=False)

        assert declared_fields(Parcel)["contents"].to_cls is UserEntity
        with domain.domain_context():
            parcel = Parcel(contents=UserEntity(name="Lamp"))
        assert parcel.contents.name == "Lamp"
        assert UserEvent.meta_.part_of is Parcel
