"""The item lookups on a list of value objects or dicts, which Elasticsearch cannot match."""

import contextlib

import pytest
from elasticsearch.exceptions import NotFoundError

from protean import Aggregate, ValueObject
from protean.exceptions import DatabaseError
from protean.fields import FieldSpec, field
from tests.shared import provider_adapter

pytestmark = pytest.mark.elasticsearch


class Stop(ValueObject):
    city: str


class Itinerary(Aggregate):
    stops: list[Stop] = field(default_factory=list)
    notes = FieldSpec(list[dict], content_type=dict, default=list)


@pytest.fixture
def repository(test_domain):
    test_domain.register(Itinerary)
    test_domain.init(traverse=False)
    provider = provider_adapter(test_domain, "default")
    repository = test_domain.repository_for(Itinerary)
    index = repository._dao.database_model_cls._index
    with contextlib.suppress(NotFoundError):
        index.delete(using=provider.get_connection())
    provider.create_schema()
    repository.add(Itinerary(stops=[Stop(city="Pune")], notes=[{"city": "Pune"}]))

    yield repository

    with contextlib.suppress(NotFoundError):
        index.delete(using=provider.get_connection())


@pytest.mark.parametrize("lookup", ["any", "overlap"])
@pytest.mark.parametrize(
    "name, item", [("stops", Stop(city="Pune")), ("notes", {"city": "Pune"})]
)
def test_any_and_overlap_find_no_row(repository, lookup, name, item):
    assert repository.query.all().total == 1
    assert repository.query.filter(**{f"{name}__{lookup}": [item]}).all().total == 0


def test_contains_with_a_value_object_raises(repository):
    with pytest.raises(DatabaseError):
        repository.query.filter(stops__contains=[Stop(city="Pune")]).all()
