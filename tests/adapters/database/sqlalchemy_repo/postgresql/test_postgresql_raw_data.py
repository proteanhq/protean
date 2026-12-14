import pytest

from .elements import Person


@pytest.fixture
def person_dao(test_domain):
    test_domain.register(Person)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(Person)
    repo.add(Person(first_name="Ann", last_name="Lee"))
    repo.add(Person(first_name="Bob", last_name="Ray"))
    return repo._dao


@pytest.mark.postgresql
class TestRawQueryData:
    def test_raw_binds_data_to_named_placeholders(self, person_dao):
        table = person_dao._adapter.schema_name

        result = person_dao.query.raw(
            f"SELECT * FROM {table} WHERE first_name = :name", {"name": "Ann"}
        )

        assert result.total == 1
        assert result.items[0].first_name == "Ann"
        assert result.items[0].last_name == "Lee"

    def test_raw_without_data_runs_the_query_as_written(self, person_dao):
        table = person_dao._adapter.schema_name

        result = person_dao.query.raw(f"SELECT * FROM {table}")

        assert sorted(item.first_name for item in result.items) == ["Ann", "Bob"]
