import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.unit_of_work import UnitOfWork
from protean.fields import Auto, String
from protean.infra import dao_write
from protean.utils.query import Q


class AutoEntity(BaseAggregate):
    name: String(max_length=100)
    sequence: Auto(increment=True)


class AutoIdentifierEntity(BaseAggregate):
    id: Auto(identifier=True, increment=True)
    name: String(max_length=100)


class UniqueAutoEntity(BaseAggregate):
    name: String(max_length=100)
    number: Auto(increment=True, unique=True)


class ReferencedAutoEntity(BaseAggregate):
    name: String(max_length=100)
    seq: Auto(increment=True, referenced_as="seq_no")


class ReferencedAutoIdentifierEntity(BaseAggregate):
    ticket_no: Auto(identifier=True, increment=True, referenced_as="tno")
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
    test_domain.register(UniqueAutoEntity)
    test_domain.register(ReferencedAutoEntity)
    test_domain.register(ReferencedAutoIdentifierEntity)
    test_domain.register(NoAutoEntity)
    test_domain.register(MultipleAutoEntity)


def test_auto_field_increment_starts_from_one_and_increments(test_domain):
    entity1 = AutoEntity(name="First")
    test_domain.repository_for(AutoEntity).add(entity1)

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

    session = dao.provider._adapter.new_session()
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


def test_set_auto_fields_starts_an_unused_counter_at_one(test_domain):
    dao = test_domain.repository_for(AutoEntity)._dao
    conn = dao.provider._adapter.new_session()
    counter_key = f"{dao.schema_name}_sequence"
    assert conn._db["counters"][counter_key] == 0

    model_dict = dao.database_model_cls.from_entity(AutoEntity(name="TestCounter"))
    model_dict.pop("sequence", None)

    updated_model = dao._adapter._set_auto_fields(conn, model_dict)

    assert updated_model["sequence"] == 1
    assert conn._db["counters"][counter_key] == 1


def _numbers_by_name(test_domain, aggregate_cls, field_name):
    items = test_domain.repository_for(aggregate_cls).query.all().items
    return {item.name: getattr(item, field_name) for item in items}


def test_unique_auto_field_skips_an_explicitly_stored_number(test_domain):
    repo = test_domain.repository_for(UniqueAutoEntity)
    repo.add(UniqueAutoEntity(name="explicit", number=1))
    repo.add(UniqueAutoEntity(name="auto"))

    assert len(repo.query.all().items) == 2
    assert len(repo.query.filter(number=1).all().items) == 1
    assert _numbers_by_name(test_domain, UniqueAutoEntity, "number") == {
        "explicit": 1,
        "auto": 2,
    }


def test_auto_identifier_skips_an_explicitly_stored_id(test_domain):
    repo = test_domain.repository_for(AutoIdentifierEntity)
    repo.add(AutoIdentifierEntity(id=1, name="explicit"))
    repo.add(AutoIdentifierEntity(name="auto"))

    stored = repo.query.all().items
    assert sorted((item.id, item.name) for item in stored) == [
        (1, "explicit"),
        (2, "auto"),
    ]


def test_auto_field_continues_after_an_explicit_number_in_an_empty_store(
    test_domain,
):
    repo = test_domain.repository_for(UniqueAutoEntity)
    repo.add(UniqueAutoEntity(name="explicit", number=3))
    repo.add(UniqueAutoEntity(name="first"))
    repo.add(UniqueAutoEntity(name="second"))

    assert _numbers_by_name(test_domain, UniqueAutoEntity, "number") == {
        "explicit": 3,
        "first": 4,
        "second": 5,
    }


def test_auto_field_assigns_one_two_three_without_explicit_numbers(test_domain):
    repo = test_domain.repository_for(UniqueAutoEntity)
    for name in ["a", "b", "c"]:
        repo.add(UniqueAutoEntity(name=name))

    assert _numbers_by_name(test_domain, UniqueAutoEntity, "number") == {
        "a": 1,
        "b": 2,
        "c": 3,
    }


def test_unique_auto_field_skips_an_explicit_number_in_one_unit_of_work(
    test_domain,
):
    with UnitOfWork():
        repo = test_domain.repository_for(UniqueAutoEntity)
        repo.add(UniqueAutoEntity(name="explicit", number=1))
        repo.add(UniqueAutoEntity(name="auto"))

    assert _numbers_by_name(test_domain, UniqueAutoEntity, "number") == {
        "explicit": 1,
        "auto": 2,
    }


def test_auto_identifier_skips_an_explicit_id_in_one_unit_of_work(test_domain):
    with UnitOfWork():
        repo = test_domain.repository_for(AutoIdentifierEntity)
        repo.add(AutoIdentifierEntity(id=1, name="explicit"))
        repo.add(AutoIdentifierEntity(name="auto"))

    stored = test_domain.repository_for(AutoIdentifierEntity).query.all().items
    assert sorted((item.id, item.name) for item in stored) == [
        (1, "explicit"),
        (2, "auto"),
    ]


def test_explicit_number_in_one_unit_of_work_moves_the_counter_for_the_next(
    test_domain,
):
    with UnitOfWork():
        test_domain.repository_for(UniqueAutoEntity).add(
            UniqueAutoEntity(name="explicit", number=1)
        )

    with UnitOfWork():
        test_domain.repository_for(UniqueAutoEntity).add(UniqueAutoEntity(name="auto"))

    assert _numbers_by_name(test_domain, UniqueAutoEntity, "number") == {
        "explicit": 1,
        "auto": 2,
    }


def test_update_to_an_explicit_number_moves_the_counter(test_domain):
    repo = test_domain.repository_for(AutoEntity)
    entity = AutoEntity(name="updated")
    repo.add(entity)
    assert entity.sequence == 1

    entity.sequence = 10
    repo.add(entity)
    assert repo.get(entity.id).sequence == 10

    repo.add(AutoEntity(name="next"))

    assert _numbers_by_name(test_domain, AutoEntity, "sequence") == {
        "updated": 10,
        "next": 11,
    }


def test_explicit_number_below_the_counter_leaves_it_unchanged(test_domain):
    repo = test_domain.repository_for(AutoEntity)
    repo.add(AutoEntity(name="first"))
    repo.add(AutoEntity(name="second"))
    repo.add(AutoEntity(name="explicit", sequence=1))
    repo.add(AutoEntity(name="third"))

    assert _numbers_by_name(test_domain, AutoEntity, "sequence") == {
        "first": 1,
        "second": 2,
        "explicit": 1,
        "third": 3,
    }


def test_boolean_in_an_auto_field_leaves_the_counter_unchanged(test_domain):
    dao = test_domain.repository_for(AutoEntity)._dao
    conn = dao.provider._adapter.new_session()
    counter_key = f"{dao.schema_name}_sequence"

    model_dict = dao.database_model_cls.from_entity(AutoEntity(name="Flag"))
    model_dict["sequence"] = True
    dao._adapter._set_auto_fields(conn, model_dict)

    assert conn._db["counters"][counter_key] == 0


def test_update_all_to_an_explicit_number_moves_the_counter(test_domain):
    repo = test_domain.repository_for(UniqueAutoEntity)
    repo.add(UniqueAutoEntity(name="updated"))

    repo._dao.update_all(Q(name="updated"), {"number": 7})
    repo.add(UniqueAutoEntity(name="next"))

    assert _numbers_by_name(test_domain, UniqueAutoEntity, "number") == {
        "updated": 7,
        "next": 8,
    }


def test_auto_field_with_referenced_as_skips_an_explicit_number(test_domain):
    repo = test_domain.repository_for(ReferencedAutoEntity)
    repo.add(ReferencedAutoEntity(name="explicit", seq=5))
    repo.add(ReferencedAutoEntity(name="auto"))

    assert _numbers_by_name(test_domain, ReferencedAutoEntity, "seq") == {
        "explicit": 5,
        "auto": 6,
    }

    dao = repo._dao
    stored = dao.provider._adapter._databases[dao.schema_name].values()
    assert all("seq" not in record for record in stored)


def test_auto_identifier_with_referenced_as_is_stored_and_updated(test_domain):
    repo = test_domain.repository_for(ReferencedAutoIdentifierEntity)
    first = ReferencedAutoIdentifierEntity(name="first")
    repo.add(first)
    repo.add(ReferencedAutoIdentifierEntity(name="second"))

    assert first.ticket_no == 1
    assert repo.get(2).name == "second"

    first.name = "renamed"
    repo.add(first)

    assert repo.get(1).name == "renamed"
    dao = repo._dao
    stored = dao.provider._adapter._databases[dao.schema_name]
    assert sorted(record["tno"] for record in stored.values()) == [1, 2]
