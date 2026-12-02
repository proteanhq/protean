import pytest

from protean.core.aggregate import BaseAggregate
from protean.fields import Auto, String
from protean.infra import dao_write


class AutoEntity(BaseAggregate):
    name: String(max_length=100)
    sequence: Auto(increment=True)


class AutoIdentifierEntity(BaseAggregate):
    id: Auto(identifier=True, increment=True)
    name: String(max_length=100)


class NoAutoEntity(BaseAggregate):
    name: String(max_length=100)


class MultipleAutoEntity(BaseAggregate):
    name: String(max_length=100)
    seq1: Auto(increment=True)
    seq2: Auto(increment=True)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(AutoEntity)
    test_domain.register(AutoIdentifierEntity)
    test_domain.register(NoAutoEntity)
    test_domain.register(MultipleAutoEntity)


def test_auto_field_increment_starts_from_zero_and_increments(test_domain):
    entity1 = AutoEntity(name="First")
    test_domain.repository_for(AutoEntity).add(entity1)

    # The adapter treats a counter value of 0 as unset and calls ``next()`` again.
    saved_entity1 = test_domain.repository_for(AutoEntity).get(entity1.id)
    assert saved_entity1.sequence == 1

    entity2 = AutoEntity(name="Second")
    test_domain.repository_for(AutoEntity).add(entity2)

    saved_entity2 = test_domain.repository_for(AutoEntity).get(entity2.id)
    assert saved_entity2.sequence == 2


def test_auto_field_increment_with_identifier_field(test_domain):
    entity1 = AutoIdentifierEntity(name="First")
    test_domain.repository_for(AutoIdentifierEntity).add(entity1)

    saved_entities = test_domain.repository_for(AutoIdentifierEntity).query.all().items
    assert len(saved_entities) == 1
    assert saved_entities[0].id == 1

    entity2 = AutoIdentifierEntity(name="Second")
    test_domain.repository_for(AutoIdentifierEntity).add(entity2)

    saved_entities = test_domain.repository_for(AutoIdentifierEntity).query.all().items
    assert len(saved_entities) == 2
    saved_entities.sort(key=lambda x: x.id)
    assert saved_entities[0].id == 1
    assert saved_entities[1].id == 2


def test_add_reflects_auto_increment_value_onto_original_instance(test_domain):
    """A regression: the ``save()`` path dropped the write-back of the generated value."""
    entity = AutoEntity(name="Reflected")
    assert entity.sequence is None

    test_domain.repository_for(AutoEntity).add(entity)

    assert entity.sequence == 1


def test_add_reflects_auto_increment_identifier_onto_original_instance(test_domain):
    entity = AutoIdentifierEntity(name="Reflected")
    assert entity.id is None

    test_domain.repository_for(AutoIdentifierEntity).add(entity)

    assert entity.id == 1
    assert test_domain.repository_for(AutoIdentifierEntity).get(entity.id).name == (
        "Reflected"
    )


def test_add_reflects_multiple_auto_increment_fields_onto_original_instance(
    test_domain,
):
    entity = MultipleAutoEntity(name="Reflected")
    assert entity.seq1 is None
    assert entity.seq2 is None

    test_domain.repository_for(MultipleAutoEntity).add(entity)

    assert entity.seq1 == 1
    assert entity.seq2 == 1


def test_reflect_auto_fields_reads_object_model_via_getattr(test_domain):
    """``_reflect_auto_fields`` reads a dict model and an object model.

    The memory adapter yields only the dict model, so the test passes the helper an
    object model, the shape that SQLAlchemy and Elasticsearch yield.
    """
    from types import SimpleNamespace

    entity = AutoEntity(name="ObjectModel")
    assert entity.sequence is None

    dao_write._reflect_auto_fields(entity, SimpleNamespace(sequence=7))

    assert entity.sequence == 7


def test_create_reflects_auto_increment_value_onto_returned_instance(test_domain):
    """``create()`` is the other caller of the reverse-update helper that ``add()`` uses."""
    created = test_domain.repository_for(AutoEntity)._dao.create(name="Created")

    assert created.sequence == 1


def test_auto_field_not_overwritten_when_already_set(test_domain):
    entity = AutoEntity(name="PreSet")

    dao = test_domain.repository_for(AutoEntity)._dao
    model_dict = dao.database_model_cls.from_entity(entity)
    model_dict["sequence"] = 999

    session = dao.provider.new_session()
    updated_model = dao._adapter._set_auto_fields(session, model_dict)

    assert updated_model["sequence"] == 999


def test_multiple_auto_fields_get_separate_counters(test_domain):
    entity1 = MultipleAutoEntity(name="First")
    test_domain.repository_for(MultipleAutoEntity).add(entity1)

    saved_entity1 = test_domain.repository_for(MultipleAutoEntity).get(entity1.id)
    assert saved_entity1.seq1 == 1
    assert saved_entity1.seq2 == 1

    entity2 = MultipleAutoEntity(name="Second")
    test_domain.repository_for(MultipleAutoEntity).add(entity2)

    saved_entity2 = test_domain.repository_for(MultipleAutoEntity).get(entity2.id)
    assert saved_entity2.seq1 == 2
    assert saved_entity2.seq2 == 2


def test_auto_field_counters_are_per_schema(test_domain):
    auto_entity = AutoEntity(name="Auto")
    test_domain.repository_for(AutoEntity).add(auto_entity)

    multi_entity = MultipleAutoEntity(name="Multi")
    test_domain.repository_for(MultipleAutoEntity).add(multi_entity)

    saved_auto = test_domain.repository_for(AutoEntity).get(auto_entity.id)
    saved_multi = test_domain.repository_for(MultipleAutoEntity).get(multi_entity.id)

    assert saved_auto.sequence == 1
    assert saved_multi.seq1 == 1


def test_auto_field_counter_handles_zero_start_correctly(test_domain):
    dao = test_domain.repository_for(AutoEntity)._dao
    conn = dao.provider.new_session()

    counter_key = f"{dao.schema_name}_sequence"

    first_counter = next(conn._db["counters"][counter_key])
    assert first_counter == 0

    second_counter = next(conn._db["counters"][counter_key])
    assert second_counter == 1

    entity = AutoEntity(name="TestCounter")
    model_dict = dao.database_model_cls.from_entity(entity)

    if "sequence" in model_dict:
        del model_dict["sequence"]

    updated_model = dao._adapter._set_auto_fields(conn, model_dict)

    # The two ``next()`` calls above took 0 and 1, so the adapter's next value is 2.
    assert updated_model["sequence"] == 2
