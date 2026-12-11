"""``DAO.delete_top`` deletes a bounded batch of rows for outbox cleanup.

These tests run on the in-memory adapter. The tests in
``tests/adapters/database/generic/test_bulk_operations.py`` cover the other
adapters. The tests under ``tests/adapters/database/sqlalchemy_repo/`` cover
the SQLAlchemy single-statement path.
"""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.fields import Integer, String
from protean.infra.dao import portable_delete_top
from protean.utils.query import Q


class Widget(BaseAggregate):
    status = String(max_length=20, default="active")
    rank = Integer(default=0)


@pytest.fixture(autouse=True)
def setup(test_domain):
    test_domain.register(Widget)
    test_domain.init(traverse=False)
    return test_domain


@pytest.fixture
def dao(test_domain):
    return test_domain.repository_for(Widget)._dao


@pytest.fixture
def seed(test_domain):
    def _seed(count, status="active"):
        repo = test_domain.repository_for(Widget)
        for i in range(count):
            repo.add(Widget(status=status, rank=i))

    return _seed


class TestDeleteTopContract:
    def test_deletes_up_to_limit_and_returns_count(self, dao, seed):
        seed(7)

        deleted = dao.delete_top(Q(), limit=3)

        assert deleted == 3
        assert dao.query.count() == 4

    def test_deletes_fewer_than_limit_when_table_is_small(self, dao, seed):
        seed(2)

        deleted = dao.delete_top(Q(), limit=5)

        assert deleted == 2
        assert dao.query.count() == 0

    def test_criteria_restricts_eligible_rows(self, dao, seed):
        seed(3, status="active")
        seed(4, status="stale")

        deleted = dao.delete_top(Q(status="stale"), limit=10)

        assert deleted == 4
        assert dao.query.count() == 3
        assert all(w.status == "active" for w in dao.query.all().items)

    def test_order_by_controls_which_rows_go_first(self, dao, seed):
        # The seeded rows have ranks 0 to 4.
        seed(5)

        dao.delete_top(Q(), limit=2, order_by="-rank")

        remaining = sorted(w.rank for w in dao.query.all().items)
        assert remaining == [0, 1, 2]

    def test_limit_zero_or_negative_deletes_nothing(self, dao, seed):
        seed(3)

        assert dao.delete_top(Q(), limit=0) == 0
        assert dao.delete_top(Q(), limit=-1) == 0
        assert dao.query.count() == 3

    def test_no_matches_returns_zero(self, dao, seed):
        seed(3, status="active")

        assert dao.delete_top(Q(status="missing"), limit=5) == 0
        assert dao.query.count() == 3


# An adapter without ``BOUNDED_DELETE`` uses ``portable_delete_top``. The memory
# adapter declares the flag, so these tests call the portable function directly.
class TestPortableDefault:
    def test_portable_default_deletes_bounded_batch(self, dao, seed):
        seed(6)

        deleted = portable_delete_top(dao, Q(), limit=4)

        assert deleted == 4
        assert dao.query.count() == 2

    def test_portable_default_honours_order_by(self, dao, seed):
        # The seeded rows have ranks 0 to 4.
        seed(5)

        portable_delete_top(dao, Q(), limit=2, order_by="-rank")

        remaining = sorted(w.rank for w in dao.query.all().items)
        assert remaining == [0, 1, 2]

    def test_portable_default_limit_zero(self, dao, seed):
        seed(3)

        assert portable_delete_top(dao, Q(), limit=0) == 0
        assert dao.query.count() == 3

    def test_portable_default_no_matches(self, dao, seed):
        seed(3, status="active")

        assert portable_delete_top(dao, Q(status="missing"), limit=5) == 0
        assert dao.query.count() == 3

    def test_portable_default_chunks_large_in_clause(self, dao, seed):
        # SQLite allows 999 variables in a statement, so the portable path
        # splits a delete of 1000 ids into batches.
        seed(1000)

        delete_all_calls = []
        original = dao.delete_all

        def spy(criteria):
            delete_all_calls.append(criteria)
            return original(criteria)

        dao.delete_all = spy

        deleted = portable_delete_top(dao, Q(), limit=1000)

        assert deleted == 1000
        assert dao.query.count() == 0
        # Batches of 900 ids make two ``delete_all`` calls for 1000 ids.
        assert len(delete_all_calls) == 2
