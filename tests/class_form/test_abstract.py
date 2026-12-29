"""``abstract=True`` on a class statement registers nothing and adds no ``id``."""

import pytest

import protean
from protean import Aggregate, Domain, Entity
from protean.fields import auto, field
from protean.utils.reflection import declared_fields, has_fields, id_field

pytestmark = pytest.mark.no_test_domain

KINDS = [
    "Aggregate",
    "ApplicationService",
    "Command",
    "CommandHandler",
    "DatabaseModel",
    "DomainService",
    "Entity",
    "Event",
    "EventHandler",
    "EventSourcedRepository",
    "ProcessManager",
    "Projection",
    "Projector",
    "Query",
    "QueryHandler",
    "Repository",
    "Subscriber",
    "Upcaster",
    "ValueObject",
]


def _registered(domain):
    return [
        record
        for kind in domain.registry._elements.values()
        for record in kind.values()
    ]


@pytest.mark.parametrize("kind", KINDS)
def test_an_abstract_class_statement_registers_nothing(kind):
    shop = Domain(name="Shop")
    base = getattr(protean, kind)

    abstract = type(base)(
        f"Abstract{kind}", (base,), {"__module__": __name__}, domain=shop, abstract=True
    )

    assert abstract.meta_.abstract is True
    assert _registered(shop) == []


@pytest.mark.parametrize("kind", ["Aggregate", "Entity", "ProcessManager"])
def test_an_abstract_class_statement_adds_no_id(kind):
    base = getattr(protean, kind)

    abstract = type(base)(
        f"Abstract{kind}",
        (base,),
        {
            "__module__": __name__,
            "__annotations__": {"label": str | None},
            "label": None,
        },
        abstract=True,
    )

    assert has_fields(abstract)
    assert "id" not in declared_fields(abstract)
    assert "label" in declared_fields(abstract)


def test_a_concrete_class_statement_adds_an_id():
    class Order(Aggregate):
        label: str | None = None

    assert "id" in declared_fields(Order)


def test_a_subclass_that_declares_its_identifier_gets_no_id():
    shop = Domain(name="Shop")

    class Base(Aggregate, abstract=True):
        label: str | None = None

    class Order(Base, domain=shop):
        order_id: str = auto(identifier=True)

    shop.init(traverse=False)

    assert [record.cls for record in shop.registry.aggregates.values()] == [Order]
    assert id_field(Order).field_name == "order_id"
    assert "id" not in declared_fields(Order)
    assert "label" in declared_fields(Order)


def test_concrete_entities_share_fields_through_an_abstract_entity():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        items: list["LineItem"] = field(default_factory=list)

    class Priced(Entity, abstract=True):
        price: str | None = None

    class LineItem(Priced, domain=shop, part_of=Order):
        sku: str | None = None

    shop.init(traverse=False)

    assert [record.cls for record in shop.registry.entities.values()] == [LineItem]
    assert {"price", "sku", "id"} <= set(declared_fields(LineItem))


def test_a_subclass_of_an_abstract_base_without_keywords_is_concrete():
    class Base(Aggregate, abstract=True):
        name: str | None = None

    class Mid(Base):
        pass

    assert Mid.meta_.abstract is False
    assert "id" in declared_fields(Mid)


def test_an_abstract_intermediate_class_passes_no_id_to_its_subclass():
    shop = Domain(name="Shop")

    class Base(Aggregate, abstract=True):
        name: str | None = None

    class Mid(Base, abstract=True):
        pass

    class Leaf(Mid, domain=shop):
        order_id: str = auto(identifier=True)

    assert id_field(Leaf).field_name == "order_id"
    assert "id" not in declared_fields(Leaf)
    assert [record.cls for record in shop.registry.aggregates.values()] == [Leaf]
