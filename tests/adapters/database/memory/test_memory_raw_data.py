import pytest

from protean import Aggregate
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields import field


class Person(Aggregate):
    name: str | None = field(max_length=50, default=None)


@pytest.fixture
def dao(test_domain):
    test_domain.register(Person)
    test_domain.init(traverse=False)
    dao = test_domain.repository_for(Person)._dao
    dao.create(name="John")
    dao.create(name="Jane")
    return dao


def test_raw_with_data_raises_not_supported(dao):
    with pytest.raises(NotSupportedError, match="memory adapter cannot bind"):
        dao.query.raw('{"name": "John"}', {"name": "John"})


@pytest.mark.parametrize("data", ["John", ("John",), [("name", "John")], [], 0])
def test_raw_with_non_mapping_data_raises_incorrect_usage(dao, data):
    with pytest.raises(IncorrectUsageError, match="must be a mapping"):
        dao.query.raw('{"name": "John"}', data)


@pytest.mark.parametrize("data", [None, {}])
def test_raw_with_empty_data_runs_the_query(dao, data):
    result = dao.query.raw('{"name": "John"}', data)

    assert [item.name for item in result.items] == ["John"]


def test_raise_leaves_the_cached_result_in_place(dao):
    queryset = dao.query
    queryset.raw('{"name": "John"}')

    with pytest.raises(NotSupportedError):
        queryset.raw('{"name": "Jane"}', {"name": "Jane"})

    assert [item.name for item in queryset] == ["John"]
