"""The column of a declared ``via`` link keeps the options of its field (#2863)."""

import pytest
from sqlalchemy import inspect, text

from protean import Aggregate, Entity
from protean.fields import field
from protean.fields.association import _HasMany
from tests.shared import provider_adapter


class Museum(Aggregate):
    name: str | None = field(max_length=50, default=None)
    exhibits = _HasMany("Exhibit", via="museum_ref")


class Exhibit(Entity, part_of=Museum):
    title: str | None = field(max_length=50, default=None)
    museum_ref: str = field(unique=True, max_length=77)


@pytest.fixture
def provider(test_domain):
    test_domain.register(Museum)
    test_domain.register(Exhibit)
    test_domain.init(traverse=False)
    provider = provider_adapter(test_domain, "default")
    provider.create_schema()
    yield provider
    provider.drop_schema()


@pytest.mark.sqlite
class TestViaLinkColumn:
    def test_the_declared_column_is_the_only_link(self, provider):
        columns = {
            column["name"]: column
            for column in inspect(provider._engine).get_columns("exhibit")
        }

        assert "museum_id" not in columns
        assert columns["museum_ref"]["type"].length == 77
        assert columns["museum_ref"]["nullable"] is False

    def test_the_declared_column_stays_unique(self, provider):
        inspector = inspect(provider._engine)
        unique = [
            constraint["column_names"]
            for constraint in inspector.get_unique_constraints("exhibit")
        ]

        assert ["museum_ref"] in unique

    def test_a_row_with_the_old_default_column_loads(self, test_domain, provider):
        museum = Museum(name="m", exhibits=[Exhibit(title="e", museum_ref="none yet")])
        with provider._engine.begin() as connection:
            connection.execute(text("ALTER TABLE exhibit ADD COLUMN museum_id TEXT"))
        repo = test_domain.repository_for(Museum)
        repo.add(museum)
        with provider._engine.begin() as connection:
            connection.execute(text("UPDATE exhibit SET museum_id = museum_ref"))

        loaded = repo.get(museum.id)

        assert [exhibit.title for exhibit in loaded.exhibits] == ["e"]
        assert loaded.exhibits[0].museum is loaded
