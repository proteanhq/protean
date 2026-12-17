import pytest

from protean import Aggregate, Entity
from protean.fields import HasMany, HasOne, Integer, String


class University(Aggregate):
    name: String(max_length=50)
    departments = HasMany("Department")


class Department(Entity, part_of=University):
    name: String(max_length=50)
    dean = HasOne("Dean")


class Dean(Entity, part_of=Department):
    name: String(max_length=50)
    age: Integer(min_value=21)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(University)
    test_domain.register(Department)
    test_domain.register(Dean)
    test_domain.init(traverse=False)


def test_aggregate_aggregate_cluster():
    assert University.meta_.aggregate_cluster == University


def test_entity_aggregate_cluster():
    assert Department.meta_.part_of == University
    assert Department.meta_.aggregate_cluster == University


def test_2nd_level_entity_aggregate_cluster():
    assert Dean.meta_.part_of == Department
    assert Dean.meta_.aggregate_cluster == University
