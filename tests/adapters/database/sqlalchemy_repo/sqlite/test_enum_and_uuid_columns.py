"""SQLite stores an Enum member's value and a ``UUID`` in a ``GUID`` column.

Before this, the insert handed the member to the driver, which raised "type
'Color' is not supported".
"""

import enum
import uuid

import pytest

from protean import Aggregate, ValueObject
from protean.fields import ValueObject as ValueObjectField
from tests.shared import provider_adapter


class Color(enum.Enum):
    RED = "red"
    BLUE = "blue"


class Size(enum.Enum):
    SMALL = 1
    LARGE = 2


class Tag(ValueObject):
    color: Color | None = None
    ref: uuid.UUID | None = None


class Swatch(Aggregate):
    color: Color | None = None
    size: Size | None = None
    ref: uuid.UUID | None = None
    tag = ValueObjectField(Tag)


@pytest.fixture
def swatch_repository(test_domain):
    test_domain.register(Tag)
    test_domain.register(Swatch)
    test_domain.init(traverse=False)

    provider = provider_adapter(test_domain, "default")
    repository = test_domain.repository_for(Swatch)
    table = repository._dao.database_model_cls.__table__
    # The test database is a file, so a table left by an earlier run would
    # hide the column types this run builds.
    table.drop(provider._engine, checkfirst=True)
    table.create(provider._engine)
    return repository


@pytest.mark.sqlite
class TestEnumAndUuidColumnsOnSqlite:
    def test_the_columns_take_the_value_types(self, swatch_repository, test_domain):
        # SQLite reports the types the table was created with.
        rows = test_domain.databases["default"].raw("PRAGMA table_info(swatch)")
        types = {row[1]: row[2] for row in rows}

        assert types["color"] == "VARCHAR"
        assert types["size"] == "INTEGER"
        assert types["ref"] == "CHAR(32)"
        assert types["tag_color"] == "VARCHAR"
        assert types["tag_ref"] == "CHAR(32)"

    def test_a_raw_select_reads_the_member_values(self, swatch_repository, test_domain):
        ref = uuid.uuid4()
        swatch_repository.add(
            Swatch(
                color=Color.RED,
                size=Size.SMALL,
                ref=ref,
                tag=Tag(color=Color.BLUE, ref=ref),
            )
        )

        rows = list(
            test_domain.databases["default"].raw(
                "SELECT color, size, ref, tag_color, tag_ref FROM swatch"
            )
        )

        assert rows == [("red", 1, ref.hex, "blue", ref.hex)]

    def test_the_aggregate_loads_members_and_uuids(self, swatch_repository):
        ref = uuid.uuid4()
        swatch = Swatch(color=Color.RED, size=Size.SMALL, ref=ref, tag=Tag(ref=ref))
        swatch_repository.add(swatch)

        loaded = swatch_repository.get(swatch.id)

        assert loaded.color is Color.RED
        assert loaded.size is Size.SMALL
        assert type(loaded.ref) is uuid.UUID
        assert loaded.ref == ref
        assert type(loaded.tag.ref) is uuid.UUID
