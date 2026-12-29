import pytest

from protean import Aggregate, Entity
from protean.fields import field


class University(Aggregate):
    name: str | None = field(max_length=50, default=None)
    departments: list["Department"] = field(default_factory=list)


class Department(Entity, part_of=University):
    name: str | None = field(max_length=50, default=None)
    dean: "Dean | None" = None


class Dean(Entity, part_of=Department):
    name: str | None = field(max_length=50, default=None)
    age: int | None = field(min_value=21, default=None)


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
