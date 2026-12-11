import pytest

from protean.core.aggregate import BaseAggregate
from protean.fields import String


class User(BaseAggregate):
    email: String(max_length=255, required=True, unique=True)
    password: String(max_length=3026)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(User)


def test_memory_dao_repr(test_domain):
    dao = test_domain.repository_for(User)._dao
    assert str(dao._adapter) == "DictDAO <User>"
    assert str(dao) == "DAO <User> over DictDAO <User>"


def test_delete_all_without_criteria_returns_deleted_count(test_domain):
    """The count matches what the SQLAlchemy and Elasticsearch adapters return."""
    dao = test_domain.repository_for(User)._dao
    dao.create(email="a@example.com", password="x")
    dao.create(email="b@example.com", password="y")
    dao.create(email="c@example.com", password="z")

    deleted = dao.delete_all()

    assert deleted == 3
    assert dao.query.all().total == 0
