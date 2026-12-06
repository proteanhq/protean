"""A class the framework builds on an element base registers in no domain."""

import pytest

from protean import Aggregate, DatabaseModel, Domain
from protean.adapters.database.memory import MemoryModel
from protean.fields import String
from protean.utils.class_form import FRAMEWORK_BUILT

pytestmark = pytest.mark.no_test_domain

FRAMEWORK_CLASSES = [
    ("protean.adapters.database.memory", "MemoryModel"),
    ("protean.adapters.database.sqlalchemy", "SqlalchemyModel"),
    ("protean.adapters.database.elasticsearch", "ElasticsearchModel"),
    ("protean.utils.outbox", "Outbox"),
    ("protean.utils.outbox", "OutboxRepository"),
    ("protean.utils.consume_idempotency", "ProcessedMessage"),
    ("protean.utils.consume_idempotency", "ProcessedMessageRepository"),
]


def _database_model_records(domain):
    return list(domain.registry.database_models.values())


def test_a_class_form_database_model_saves_and_loads_on_memory():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name = String()

    class OrderModel(DatabaseModel, domain=shop, part_of=Order):
        pass

    shop.init(traverse=False)

    with shop.domain_context():
        repository = shop.repository_for(Order)
        repository.add(Order(id="o1", name="First"))

        assert repository.get("o1").name == "First"

        built = repository._database_model
        assert built.__dict__.get(FRAMEWORK_BUILT) is True
        assert built.meta_.part_of is Order
        assert issubclass(built, OrderModel)

    records = _database_model_records(shop)
    assert len(records) == 1
    assert records[0].cls is OrderModel


def test_a_subclass_of_a_marked_class_does_not_inherit_the_mark():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name = String()

    class ProviderModel(MemoryModel, domain=shop, part_of=Order):
        pass

    assert FRAMEWORK_BUILT not in ProviderModel.__dict__
    registered = [record.cls for record in _database_model_records(shop)]
    assert registered == [ProviderModel]


@pytest.mark.parametrize("module_name, class_name", FRAMEWORK_CLASSES)
def test_each_framework_class_carries_the_mark(module_name, class_name):
    module = pytest.importorskip(module_name)
    cls = getattr(module, class_name)

    assert cls.__dict__.get(FRAMEWORK_BUILT) is True


def test_the_mark_keeps_a_subclass_of_a_class_with_a_domain_out_of_it():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name = String()

    OrderCopy = type(
        "OrderCopy", (Order,), {"__module__": __name__, FRAMEWORK_BUILT: True}
    )

    aggregates = [record.cls for record in shop.registry.aggregates.values()]
    assert aggregates == [Order]
    assert OrderCopy not in aggregates


def test_a_subclass_without_the_mark_registers_in_the_domain():
    shop = Domain(name="Shop")

    class Order(Aggregate, domain=shop):
        name = String()

    OrderCopy = type("OrderCopy", (Order,), {"__module__": __name__})

    aggregates = [record.cls for record in shop.registry.aggregates.values()]
    assert aggregates == [Order, OrderCopy]
