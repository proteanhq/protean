from typing import Any

import pytest

from protean import Aggregate
from protean.fields import field
from tests.shared import provider_adapter


class Ledger(Aggregate):
    name: str | None = field(max_length=50, default=None)
    history: list[Any] | None


@pytest.fixture
def ledger_repository(test_domain):
    test_domain.register(Ledger)
    test_domain.init(traverse=False)
    provider = provider_adapter(test_domain, "default")
    repository = test_domain.repository_for(Ledger)
    table = repository._dao.database_model_cls.__table__
    table.drop(provider._engine, checkfirst=True)
    table.create(provider._engine)
    return repository


@pytest.mark.sqlite
def test_none_saves_into_not_null_list_column(ledger_repository):
    """``None`` is saved as the JSON value ``null``.

    A list field that admits ``None`` and has no default takes a NOT NULL column.
    """
    ledger = Ledger(name="Empty", history=None)
    ledger_repository.add(ledger)

    assert ledger_repository.get(ledger.id).history is None
