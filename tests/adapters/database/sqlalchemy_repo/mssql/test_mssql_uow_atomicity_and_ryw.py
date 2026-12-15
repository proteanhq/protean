"""Unit of Work checks on MSSQL that the conformance suite cannot run.

Read-your-writes and commit and rollback atomicity are in
``tests/conformance/database/test_read_your_writes.py``. The tests here bump the
stored version with a raw ``UPDATE`` on a second connection while a Unit of Work
is open. SQLite locks the whole database against that write.

The PostgreSQL file also checks that a second connection cannot see a pending
write. MSSQL's default read-committed level uses row locks, so that read would
block on the uncommitted row and never return 0.

The aggregates have the names ``Register``, ``Posting`` and ``Wallet``, as in the
PostgreSQL file. The names keep their tables apart from other tables in this
directory.
"""

import pytest
from sqlalchemy import text

from protean import Domain, UnitOfWork
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import ExpectedVersionError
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
        domain.close()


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


class TestUoWAtomicity:
    def test_cross_table_commit_is_atomic(self, uow_domain):
        """A failed flush on one table rolls back the write to the other table.

        This is the transactional outbox shape: a domain write and an outbox
        message in two tables. The conformance suite checks that a commit
        persists both.
        """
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
