from types import MappingProxyType

import pytest

from protean.exceptions import IncorrectUsageError

from .elements import Person


@pytest.fixture
def person_dao(test_domain):
    test_domain.register(Person)
    test_domain.init(traverse=False)
    repo = test_domain.repository_for(Person)
    repo.add(Person(first_name="Ann", last_name="Lee"))
    repo.add(Person(first_name="Ann", last_name="O'Neil"))
    repo.add(Person(first_name="Bob", last_name="Ray"))
    return repo._dao


@pytest.mark.sqlite
class TestRawQueryData:
    def test_raw_binds_data_to_named_placeholders(self, person_dao):
        table = person_dao._adapter.schema_name

        result = person_dao.query.raw(
            f"SELECT * FROM {table} WHERE first_name = :first AND last_name = :last",
            {"first": "Ann", "last": "O'Neil"},
        )

        assert [(item.first_name, item.last_name) for item in result.items] == [
            ("Ann", "O'Neil")
        ]

    def test_raw_without_data_runs_the_query_as_written(self, person_dao):
        table = person_dao._adapter.schema_name

        result = person_dao.query.raw(f"SELECT * FROM {table}")

        assert sorted(item.last_name for item in result.items) == [
            "Lee",
            "O'Neil",
            "Ray",
        ]

    @pytest.mark.parametrize("data", ["Ann", ("Ann",), [{"name": "Ann"}], [], 0])
    def test_raw_with_non_mapping_data_raises_incorrect_usage(self, person_dao, data):
        table = person_dao._adapter.schema_name

        with pytest.raises(IncorrectUsageError, match="must be a mapping"):
            person_dao.query.raw(
                f"SELECT * FROM {table} WHERE first_name = :name", data
            )

    def test_rerun_binds_the_values_of_the_original_call(self, person_dao):
        table = person_dao._adapter.schema_name
        data = {"name": "Nobody"}
        queryset = person_dao.query
        queryset.raw(f"SELECT * FROM {table} WHERE first_name = :name", data)

        data["name"] = "Ann"

        assert len(queryset) == 0

    def test_rerun_binds_the_original_value_after_an_in_place_change(self, person_dao):
        table = person_dao._adapter.schema_name
        name = bytearray(b"Nobody")
        queryset = person_dao.query
        queryset.raw(
            f"SELECT * FROM {table} WHERE first_name = CAST(:name AS TEXT)",
            {"name": name},
        )

        name[:] = b"Ann"

        assert len(queryset) == 0

    def test_rerun_accepts_a_read_only_mapping(self, person_dao):
        table = person_dao._adapter.schema_name
        queryset = person_dao.query
        queryset.raw(
            f"SELECT * FROM {table} WHERE first_name = :name",
            MappingProxyType({"name": "Nobody"}),
        )

        assert len(queryset) == 0
