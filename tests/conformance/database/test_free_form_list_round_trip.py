"""A free-form list keeps the type of each item through a save and a load."""

from typing import Any

import pytest

from protean import Aggregate
from protean.fields import field
from protean.fields.tracked import _TrackedDict
from protean.port.database import DatabaseCapabilities


class Journal(Aggregate):
    name: str | None = field(max_length=50, default=None)
    history: list[Any] = field(default_factory=list)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Journal)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
@pytest.mark.parametrize(
    "history",
    [[1, 2], [True], ["a", 1, 2.5, True], [{"k": 1}]],
    ids=["integers", "boolean", "mixed", "dict"],
)
def test_free_form_list_round_trips_item_types(test_domain, history):
    # Elasticsearch maps every item of an array to one field type, so it
    # rejects a document whose list mixes strings and numbers.
    provider = test_domain.config["databases"]["default"]["provider"]
    on_elasticsearch = provider == "elasticsearch"
    if on_elasticsearch and len({type(item) for item in history}) > 1:
        pytest.skip("Elasticsearch rejects a list that mixes item types")

    repo = test_domain.repository_for(Journal)
    journal = Journal(name="j", history=history)
    repo.add(journal)

    loaded = repo.get(journal.id).history
    assert loaded == history
    # ``True == 1``, so the item types need their own check. A dict item loads
    # as the field's tracked dict, which subclasses ``dict``.
    assert [_kind(item) for item in loaded] == [type(item) for item in history]


def _kind(item):
    return dict if type(item) is _TrackedDict else type(item)
