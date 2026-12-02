import pytest

from protean import UnitOfWork
from protean.core.aggregate import BaseAggregate
from protean.fields import Boolean, Integer, String
from protean.utils.query import Q


class UpdateTestEntity(BaseAggregate):
    name: String(max_length=100, required=True)
    category: String(max_length=50)
    value: Integer()
    active: Boolean(default=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(UpdateTestEntity)


def test_update_all_returns_count_outside_uow(test_domain):
    entity1 = UpdateTestEntity(name="Test1", category="A", value=10)
    entity2 = UpdateTestEntity(name="Test2", category="A", value=20)
    entity3 = UpdateTestEntity(name="Test3", category="B", value=30)

    test_domain.repository_for(UpdateTestEntity).add(entity1)
    test_domain.repository_for(UpdateTestEntity).add(entity2)
    test_domain.repository_for(UpdateTestEntity).add(entity3)

    dao = test_domain.repository_for(UpdateTestEntity)._dao

    update_count = dao.update_all(Q(category="A"), {"value": 999})

    assert update_count == 2

    updated_entities = dao.query.filter(category="A").all().items
    assert len(updated_entities) == 2
    for entity in updated_entities:
        assert entity.value == 999


def test_update_all_with_empty_criteria_updates_nothing(test_domain):
    entity1 = UpdateTestEntity(name="Test1", category="A", value=10)
    entity2 = UpdateTestEntity(name="Test2", category="B", value=20)

    test_domain.repository_for(UpdateTestEntity).add(entity1)
    test_domain.repository_for(UpdateTestEntity).add(entity2)

    dao = test_domain.repository_for(UpdateTestEntity)._dao

    update_count = dao.update_all(Q(category="NonExistent"), {"value": 999})

    assert update_count == 0

    all_entities = dao.query.all().items
    assert all_entities[0].value == 10
    assert all_entities[1].value == 20


def test_update_all_with_multiple_field_updates(test_domain):
    entity1 = UpdateTestEntity(name="Test1", category="A", value=10)
    entity2 = UpdateTestEntity(name="Test2", category="A", value=20)

    test_domain.repository_for(UpdateTestEntity).add(entity1)
    test_domain.repository_for(UpdateTestEntity).add(entity2)

    dao = test_domain.repository_for(UpdateTestEntity)._dao

    update_count = dao.update_all(
        Q(category="A"), {"category": "Updated", "value": 999, "name": "NewName"}
    )

    assert update_count == 2

    updated_entities = dao.query.filter(value=999).all().items
    assert len(updated_entities) == 2
    for entity in updated_entities:
        assert entity.category == "Updated"
        assert entity.value == 999
        assert entity.name == "NewName"


def test_update_all_within_uow_does_not_commit(test_domain):
    entity1 = UpdateTestEntity(name="Test1", category="A", value=10)
    entity2 = UpdateTestEntity(name="Test2", category="A", value=20)

    test_domain.repository_for(UpdateTestEntity).add(entity1)
    test_domain.repository_for(UpdateTestEntity).add(entity2)

    with UnitOfWork():
        dao = test_domain.repository_for(UpdateTestEntity)._dao

        update_count = dao.update_all(Q(category="A"), {"value": 999})

        assert update_count == 2

        updated_entities = dao.query.filter(category="A").all().items
        assert len(updated_entities) == 2
        for entity in updated_entities:
            assert entity.value == 999


def test_update_all_updates_items_in_correct_order(test_domain):
    entities = []
    for i in range(5):
        entity = UpdateTestEntity(name=f"Test{i}", category="batch", value=i)
        test_domain.repository_for(UpdateTestEntity).add(entity)
        entities.append(entity)

    dao = test_domain.repository_for(UpdateTestEntity)._dao

    update_count = dao.update_all(
        Q(category="batch"), {"value": 100, "name": "Updated"}
    )

    assert update_count == 5

    updated_entities = dao.query.filter(category="batch").all().items
    assert len(updated_entities) == 5
    for entity in updated_entities:
        assert entity.value == 100
        assert entity.name == "Updated"


def test_update_all_handles_complex_criteria(test_domain):
    entity1 = UpdateTestEntity(name="Test1", category="A", value=10)
    entity2 = UpdateTestEntity(name="Test2", category="A", value=30)
    entity3 = UpdateTestEntity(name="Test3", category="B", value=20)
    entity4 = UpdateTestEntity(name="Test4", category="A", value=40)

    test_domain.repository_for(UpdateTestEntity).add(entity1)
    test_domain.repository_for(UpdateTestEntity).add(entity2)
    test_domain.repository_for(UpdateTestEntity).add(entity3)
    test_domain.repository_for(UpdateTestEntity).add(entity4)

    dao = test_domain.repository_for(UpdateTestEntity)._dao

    complex_criteria = Q(category="A") & Q(value__gte=30)
    update_count = dao.update_all(complex_criteria, {"category": "Updated"})

    assert update_count == 2

    updated_entities = dao.query.filter(category="Updated").all().items
    assert len(updated_entities) == 2
    updated_names = {entity.name for entity in updated_entities}
    assert updated_names == {"Test2", "Test4"}

    unchanged_entities = dao.query.filter(category="A").all().items
    assert len(unchanged_entities) == 1
    assert unchanged_entities[0].name == "Test1"
