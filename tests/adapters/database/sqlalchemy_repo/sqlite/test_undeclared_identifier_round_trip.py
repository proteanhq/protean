"""An aggregate that declares no identifier keeps the injected ``id`` on SQLite."""

import pytest

from protean import Aggregate
from protean.fields import field
from tests.shared import provider_adapter


class Patron(Aggregate):
    name: str
    tags: list[str] = field(default_factory=list)


@pytest.fixture
def patron_repository(test_domain):
    test_domain.register(Patron)
    test_domain.init(traverse=False)
    provider = provider_adapter(test_domain, "default")
    repository = test_domain.repository_for(Patron)
    table = repository._dao.database_model_cls.__table__
    table.drop(provider._engine, checkfirst=True)
    table.create(provider._engine)
    return repository


@pytest.mark.sqlite
def test_an_aggregate_with_no_declared_identifier_round_trips(patron_repository):
    patron = Patron(name="Ann", tags=["vip"])
    patron_repository.add(patron)

    loaded = patron_repository.get(patron.id)

    assert loaded.id == patron.id
    assert loaded.name == "Ann"
    assert loaded.tags == ["vip"]
