from datetime import UTC, datetime

import pytest

from protean import Aggregate
from protean.fields import field, timestamp
from protean.utils.globals import g

_SENTINEL = datetime(2000, 1, 1, tzinfo=UTC)


class Ledger(Aggregate):
    name: str | None = field(max_length=50, default=None)
    created_at: datetime = timestamp(on="create")
    updated_at: datetime = timestamp(on="save")
    created_by: str | None = field(max_length=50, default=None)
    updated_by: str | None = field(max_length=50, default=None)


@pytest.mark.postgresql
def test_auto_now_and_aggregate_enricher_persist_and_retrieve(test_domain):
    test_domain.register(Ledger)

    @test_domain.aggregate_enricher
    def stamp_audit(aggregate):
        user = g.get("current_user")
        aggregate.updated_by = user
        if aggregate.created_by is None:
            aggregate.created_by = user

    test_domain.init(traverse=False)

    with test_domain.domain_context(current_user="alice"):
        repo = test_domain.repository_for(Ledger)
        ledger = Ledger(name="cash")
        repo.add(ledger)
        ledger_id = ledger.id

        got = repo.get(ledger_id)
        assert got.created_at is not None and got.updated_at is not None
        assert got.created_by == "alice" and got.updated_by == "alice"

    with test_domain.domain_context(current_user="bob"):
        repo = test_domain.repository_for(Ledger)
        stored = repo.get(ledger_id)
        stored.created_at = _SENTINEL
        stored.updated_at = _SENTINEL
        stored.name = "petty cash"
        repo.add(stored)

        # The SQL DateTime column stores naive timestamps. A naive timestamp never
        # equals the tz-aware sentinel, so the asserts compare years.
        got = repo.get(ledger_id)
        assert got.created_at.year == 2000
        assert got.updated_at.year != 2000
        assert got.created_by == "alice"
        assert got.updated_by == "bob"


@pytest.mark.postgresql
def test_dao_update_lifecycle_and_opt_out_on_sqlalchemy(test_domain):
    test_domain.register(Ledger)

    @test_domain.aggregate_enricher
    def stamp_audit(aggregate):
        aggregate.updated_by = g.get("current_user")
        if aggregate.created_by is None:
            aggregate.created_by = g.get("current_user")

    test_domain.init(traverse=False)

    with test_domain.domain_context(current_user="alice"):
        repo = test_domain.repository_for(Ledger)
        ledger = Ledger(name="cash")
        repo.add(ledger)
        ledger_id = ledger.id

    with test_domain.domain_context(current_user="bob"):
        repo = test_domain.repository_for(Ledger)
        stored = repo.get(ledger_id)
        stored.updated_at = _SENTINEL
        repo._dao.update(stored, name="petty cash")

        got = repo.get(ledger_id)
        assert got.updated_at.year != 2000
        assert got.updated_by == "bob"

    with test_domain.domain_context(current_user="carol"):
        repo = test_domain.repository_for(Ledger)
        stored = repo.get(ledger_id)
        stored.updated_at = _SENTINEL
        repo._dao.update(stored, name="cash box", apply_hooks=False)

        got = repo.get(ledger_id)
        assert got.name == "cash box"
        assert got.updated_at.year == 2000
        assert got.updated_by == "bob"
