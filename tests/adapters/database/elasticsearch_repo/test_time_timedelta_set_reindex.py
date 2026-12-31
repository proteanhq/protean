"""Run the Elasticsearch steps of the 0.19 guide on an index with the mapping of 0.18."""

import datetime
import json
import pathlib

import pytest

from hooks.migration_guide import assemble
from protean import Aggregate
from tests.shared import provider_adapter

pytestmark = pytest.mark.elasticsearch

MIGRATION_GUIDE = (
    pathlib.Path(__file__).parents[4] / "docs" / "guides" / "migration" / "v0-19.md"
)

CREATE_COPY = '{"mappings": {"dynamic": false}}'

COPY = '{"source": {"index": "slot"}, "dest": {"index": "slot-copy"}}'

COPY_BACK = '{"source": {"index": "slot-copy"}, "dest": {"index": "slot"}}'

OLD_MAPPING = {
    "properties": {
        "id": {"type": "keyword"},
        "title": {"type": "keyword"},
        "opens": {"type": "keyword"},
        "length": {"type": "keyword"},
        "tags": {"type": "keyword"},
    }
}


class Slot(Aggregate):
    title: str | None = None
    opens: datetime.time | None = None
    length: datetime.timedelta | None = None
    tags: set[str] | None = None


@pytest.fixture
def connection(test_domain):
    """Give a client to a server whose ``slot`` index has the mapping of 0.18."""
    test_domain.register(Slot)
    test_domain.init(traverse=False)
    connection = provider_adapter(test_domain).get_connection()

    def delete_indexes():
        for index in ("slot", "slot-copy"):
            connection.options(ignore_status=404).indices.delete(index=index)

    delete_indexes()
    connection.indices.create(index="slot", mappings=OLD_MAPPING)
    yield connection
    delete_indexes()


def reindex(connection, body):
    response = connection.reindex(**json.loads(body), refresh=True)
    assert response["failures"] == []


def count(connection, index):
    return connection.count(index=index)["count"]


def longer_than(test_domain, length):
    query = test_domain.repository_for(Slot).query
    return {slot.id for slot in query.filter(length__gt=length)}


@pytest.mark.parametrize(
    "body",
    [CREATE_COPY, COPY, COPY_BACK],
    ids=["create-copy", "copy", "copy-back"],
)
def test_the_guide_gives_the_request(body):
    assert f"-d '{body}'" in assemble(MIGRATION_GUIDE)


def test_the_old_mapping_compares_durations_as_text(test_domain, connection):
    slot = Slot(length=datetime.timedelta(hours=10))
    test_domain.repository_for(Slot).add(slot)
    connection.indices.refresh(index="slot")

    # As text, 36000000000 sorts before 7200000000.
    assert longer_than(test_domain, datetime.timedelta(hours=2)) == set()


def test_the_steps_keep_the_documents_and_change_the_mapping(test_domain, connection):
    repo = test_domain.repository_for(Slot)
    # The date-like title comes first, so guessed types would refuse the other one.
    empty = Slot(title="2026-01-01")
    ten_hours = Slot(
        title="urgent",
        length=datetime.timedelta(hours=10),
        tags={"urgent", "late"},
    )
    repo.add(empty)
    repo.add(ten_hours)
    connection.indices.refresh(index="slot")

    connection.indices.create(index="slot-copy", **json.loads(CREATE_COPY))
    reindex(connection, COPY)
    assert count(connection, "slot-copy") == count(connection, "slot") == 2
    connection.indices.delete(index="slot")
    test_domain.setup_database()
    mapping = connection.indices.get_mapping(index="slot")["slot"]["mappings"]
    assert mapping["properties"]["length"] == {"type": "long"}
    assert mapping["properties"]["opens"] == {"type": "keyword"}
    reindex(connection, COPY_BACK)

    assert count(connection, "slot") == 2
    assert (repo.get(empty.id).title, repo.get(empty.id).length) == (
        "2026-01-01",
        None,
    )
    loaded = repo.get(ten_hours.id)
    assert (loaded.title, loaded.length, loaded.tags) == (
        ten_hours.title,
        ten_hours.length,
        ten_hours.tags,
    )
    assert longer_than(test_domain, datetime.timedelta(hours=2)) == {ten_hours.id}
