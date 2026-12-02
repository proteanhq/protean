"""Unit of Work atomicity and read-your-writes guarantees on MSSQL.

Read-your-writes means a read inside a Unit of Work sees that Unit of Work's
pending writes. The maintainer decided in ADR-0027 that the Unit of Work runs as
one real database transaction on both providers. These tests mirror
``postgresql/test_postgresql_uow_atomicity_and_ryw.py``.

Most of the tests fail on the earlier AUTOCOMMIT deferred-write model. In that
model, a flush in the middle of a Unit of Work committed durably. Read-your-writes
then failed, and a rolled-back Unit of Work could leave a half-written aggregate (#1256).

The PostgreSQL cross-connection isolation test has no MSSQL copy. MSSQL's
default read-committed level uses row locks. A ``SELECT`` on a separate
connection would block on the uncommitted row and never return 0. Every other
test has an MSSQL copy.

The aggregates have the names ``Register``, ``Posting`` and ``Wallet``, as in the
PostgreSQL file. The names keep their tables apart from other tables in this
directory.
"""

import pytest
from sqlalchemy import text

from protean import Domain, UnitOfWork
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import ExpectedVersionError, ValidationError
from protean.fields import HasMany, Integer, Reference, String
from tests.shared import MSSQL_URI, provider_adapter

pytestmark = [pytest.mark.mssql, pytest.mark.no_test_domain]


class Posting(BaseEntity):
    memo: String(max_length=100, required=False)
    register = Reference("Register")


class Register(BaseAggregate):
    title: String(max_length=100, required=False)
    postings = HasMany(Posting)


class Wallet(BaseAggregate):
    name: String(max_length=50, required=True, unique=True)
    balance: Integer(default=0)


@pytest.fixture
def uow_domain():
    """Yield a domain with its own tables.

    The teardown also removes rows that a failed Unit of Work committed durably.
    """
    domain = Domain(
        name="UoW guarantees",
        config={
            "identity_type": "uuid",
            "databases": {
                "default": {
                    "provider": "mssql",
                    "database_uri": MSSQL_URI,
                    "schema": "dbo",
                    "pool_size": 5,
                    "max_overflow": 5,
                }
            },
        },
    )
    domain.register(Register)
    domain.register(Posting, part_of=Register)
    domain.register(Wallet)
    domain.init(traverse=False)

    provider = provider_adapter(domain, "default")
    domain.repository_for(Register)._dao
    domain.repository_for(Posting)._dao
    domain.repository_for(Wallet)._dao
    provider._metadata.create_all(provider._engine)
    try:
        with domain.domain_context():
            yield domain
    finally:
        provider._metadata.drop_all(provider._engine)
        provider.close()


def _rows(domain, table: str, where: str = "", params: dict | None = None) -> int:
    """Count rows on a separate connection.

    Callers run it only after the UoW has committed or rolled back. It therefore
    never blocks on an open transaction.
    """
    provider = provider_adapter(domain, "default")
    with provider._engine.connect() as conn:
        return conn.execute(
            text(f"SELECT count(*) FROM [{table}] {where}"), params or {}
        ).scalar()


class TestReadYourWritesInUoW:
    def test_filter_sees_pending_insert(self, uow_domain):
        repo = uow_domain.repository_for(Wallet)
        with UnitOfWork():
            repo.add(Wallet(name="alice", balance=10))
            found = repo._dao.query.filter(name="alice").all()
            assert len(found.items) == 1

    def test_count_sees_pending_insert(self, uow_domain):
        repo = uow_domain.repository_for(Wallet)
        with UnitOfWork():
            repo.add(Wallet(name="bob", balance=1))
            assert repo._dao.query.filter(name="bob").all().total == 1

    def test_exists_sees_pending_insert(self, uow_domain):
        repo = uow_domain.repository_for(Wallet)
        with UnitOfWork():
            repo.add(Wallet(name="eve", balance=1))
            assert repo._dao.exists({}, name="eve") is True
            assert repo._dao.exists({}, name="absent") is False

    def test_filter_sees_pending_update(self, uow_domain):
        """A filter on the updated column forces a query the identity map cannot answer.

        The AUTOCOMMIT model ran with autoflush off. There the database still held
        the old value, and the filter returned 0 rows.
        """
        repo = uow_domain.repository_for(Wallet)
        acct = Wallet(name="frank", balance=0)
        repo.add(acct)
        with UnitOfWork():
            loaded = repo.get(acct.id)
            loaded.balance = 500
            repo.add(loaded)
            assert repo._dao.query.filter(balance=500).all().total == 1

    def test_get_sees_pending_update(self, uow_domain):
        """SQLAlchemy's identity map returns the changed object without reading committed state.

        The test passed on the AUTOCOMMIT model too and has to keep passing.
        """
        repo = uow_domain.repository_for(Wallet)
        acct = Wallet(name="carol", balance=0)
        repo.add(acct)
        with UnitOfWork():
            loaded = repo.get(acct.id)
            loaded.balance = 500
            repo.add(loaded)
            assert repo.get(acct.id).balance == 500


class TestInUoWUniqueness:
    def test_second_duplicate_in_same_uow_is_rejected(self, uow_domain):
        repo = uow_domain.repository_for(Wallet)
        with UnitOfWork():
            repo.add(Wallet(name="dup", balance=1))
            with pytest.raises(ValidationError):
                repo.add(Wallet(name="dup", balance=2))


class TestUoWAtomicity:
    def test_single_childless_aggregate_rollback(self, uow_domain):
        """This case was atomic on the AUTOCOMMIT model too, and has to stay atomic."""
        repo = uow_domain.repository_for(Wallet)
        uow = UnitOfWork()
        uow.start()
        repo.add(Wallet(name="ephemeral", balance=0))
        uow.rollback()
        assert _rows(uow_domain, "wallet") == 0

    def test_single_childless_aggregate_commit(self, uow_domain):
        repo = uow_domain.repository_for(Wallet)
        with UnitOfWork():
            repo.add(Wallet(name="kept", balance=7))
        assert _rows(uow_domain, "wallet", "WHERE name = :n", {"n": "kept"}) == 1

    def test_child_bearing_rollback_leaves_no_orphan(self, uow_domain):
        repo = uow_domain.repository_for(Register)
        uow = UnitOfWork()
        uow.start()
        register = Register(title="temp")
        register.add_postings(Posting(memo="p1"))
        repo.add(register)
        uow.rollback()
        assert _rows(uow_domain, "register") == 0
        assert _rows(uow_domain, "posting") == 0

    def test_child_bearing_commit_persists_parent_and_children(self, uow_domain):
        repo = uow_domain.repository_for(Register)
        with UnitOfWork():
            register = Register(title="kept")
            register.add_postings(Posting(memo="a"))
            register.add_postings(Posting(memo="b"))
            repo.add(register)
        assert _rows(uow_domain, "register") == 1
        assert _rows(uow_domain, "posting") == 2

    def test_cross_table_commit_is_atomic(self, uow_domain):
        """This test and the next cover the transactional outbox shape: a domain write and an outbox message in two tables."""
        provider = provider_adapter(uow_domain, "default")
        wallets = uow_domain.repository_for(Wallet)
        anchor = Wallet(name="anchor", balance=0)
        wallets.add(anchor)

        with pytest.raises(ExpectedVersionError):
            with UnitOfWork():
                uow_domain.repository_for(Register).add(Register(title="L"))
                # Another connection raises the stored version, so WHERE _version=0
                # matches no row and the UPDATE on ``wallet`` fails at the commit
                # flush.
                a = wallets.get(anchor.id)
                a.balance = 9
                wallets.add(a)
                with provider._engine.connect() as other:
                    other.execute(
                        text("UPDATE [wallet] SET _version = 1 WHERE id = :i"),
                        {"i": anchor.id},
                    )
                    other.commit()

        assert _rows(uow_domain, "register") == 0
        assert (
            _rows(
                uow_domain, "wallet", "WHERE name = :n AND balance = 9", {"n": "anchor"}
            )
            == 0
        )

    def test_cross_table_commit_persists_both(self, uow_domain):
        with UnitOfWork():
            uow_domain.repository_for(Register).add(Register(title="L"))
            uow_domain.repository_for(Wallet).add(Wallet(name="both", balance=1))
        assert _rows(uow_domain, "register") == 1
        assert _rows(uow_domain, "wallet", "WHERE name = :n", {"n": "both"}) == 1


class TestInUoWOptimisticConcurrency:
    def test_occ_conflict_at_in_uow_read_raises_expected_version_error(
        self, uow_domain
    ):
        """The version-retry path handles ``ExpectedVersionError``, so the read never raises a raw ``StaleDataError``."""
        provider = provider_adapter(uow_domain, "default")
        repo = uow_domain.repository_for(Wallet)
        anchor = Wallet(name="occ", balance=0)
        repo.add(anchor)

        with pytest.raises(ExpectedVersionError):
            with UnitOfWork():
                loaded = repo.get(anchor.id)
                loaded.balance = 99
                repo.add(loaded)
                # An out-of-band version bump leaves the pending WHERE _version=0
                # matching no row.
                with provider._engine.connect() as other:
                    other.execute(
                        text("UPDATE [wallet] SET _version = 1 WHERE id = :i"),
                        {"i": anchor.id},
                    )
                    other.commit()
                # The read autoflushes the pending guarded UPDATE, which now conflicts.
                repo._dao.query.filter(balance=99).all()

    def test_occ_conflict_at_in_uow_count_raises_expected_version_error(
        self, uow_domain
    ):
        provider = provider_adapter(uow_domain, "default")
        repo = uow_domain.repository_for(Wallet)
        anchor = Wallet(name="occ-count", balance=0)
        repo.add(anchor)

        with pytest.raises(ExpectedVersionError):
            with UnitOfWork():
                loaded = repo.get(anchor.id)
                loaded.balance = 99
                repo.add(loaded)
                with provider._engine.connect() as other:
                    other.execute(
                        text("UPDATE [wallet] SET _version = 1 WHERE id = :i"),
                        {"i": anchor.id},
                    )
                    other.commit()
                repo._dao.query.filter(balance=99).count()
