import pytest

from protean import UnitOfWork
from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import ValidationError
from protean.fields import HasMany, Integer, Reference, String
from protean.port.database import DatabaseCapabilities


class Posting(BaseEntity):
    memo: String(max_length=100, required=False)
    register = Reference("Register")


class Register(BaseAggregate):
    title: String(max_length=100, required=False)
    postings = HasMany(Posting)


class Wallet(BaseAggregate):
    name: String(max_length=50, required=True, unique=True)
    balance: Integer(default=0)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Register)
    test_domain.register(Posting, part_of=Register)
    test_domain.register(Wallet)
    test_domain.init(traverse=False)


def _total(test_domain, cls, **filters) -> int:
    return test_domain.repository_for(cls)._dao.query.filter(**filters).all().total


@pytest.mark.requires(
    DatabaseCapabilities.CRUD,
    DatabaseCapabilities.FILTER,
    DatabaseCapabilities.TRANSACTIONS,
)
class TestReadYourWritesInUoW:
    def test_filter_sees_pending_insert(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        with UnitOfWork():
            repo.add(Wallet(name="alice", balance=10))
            found = repo._dao.query.filter(name="alice").all()
            assert [wallet.name for wallet in found.items] == ["alice"]

    def test_count_sees_pending_insert(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        with UnitOfWork():
            repo.add(Wallet(name="bob", balance=1))
            assert repo._dao.query.filter(name="bob").all().total == 1

    def test_exists_sees_pending_insert(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        with UnitOfWork():
            repo.add(Wallet(name="eve", balance=1))
            assert repo._dao.exists({}, name="eve") is True
            assert repo._dao.exists({}, name="absent") is False

    def test_filter_sees_pending_update(self, test_domain):
        # A filter on the changed column needs a query, because the identity
        # map cannot answer it.
        repo = test_domain.repository_for(Wallet)
        wallet = Wallet(name="frank", balance=0)
        repo.add(wallet)
        with UnitOfWork():
            loaded = repo.get(wallet.id)
            loaded.balance = 500
            repo.add(loaded)
            assert repo._dao.query.filter(balance=500).all().total == 1

    def test_get_sees_pending_update(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        wallet = Wallet(name="carol", balance=0)
        repo.add(wallet)
        with UnitOfWork():
            loaded = repo.get(wallet.id)
            loaded.balance = 500
            repo.add(loaded)
            assert repo.get(wallet.id).balance == 500


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.TRANSACTIONS)
class TestInUoWUniqueness:
    def test_second_duplicate_in_same_uow_is_rejected(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        with UnitOfWork():
            repo.add(Wallet(name="dup", balance=1))
            with pytest.raises(ValidationError):
                repo.add(Wallet(name="dup", balance=2))


@pytest.mark.requires(DatabaseCapabilities.CRUD, DatabaseCapabilities.TRANSACTIONS)
class TestUoWAtomicity:
    def test_single_childless_aggregate_rollback(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        uow = UnitOfWork()
        uow.start()
        repo.add(Wallet(name="ephemeral", balance=0))
        uow.rollback()

        assert _total(test_domain, Wallet) == 0

    def test_single_childless_aggregate_commit(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        with UnitOfWork():
            repo.add(Wallet(name="kept", balance=7))

        assert _total(test_domain, Wallet, name="kept") == 1

    def test_child_bearing_rollback_leaves_no_orphan(self, test_domain):
        repo = test_domain.repository_for(Register)
        uow = UnitOfWork()
        uow.start()
        register = Register(title="temp")
        register.add_postings(Posting(memo="p1"))
        repo.add(register)
        uow.rollback()

        assert _total(test_domain, Register) == 0
        assert _total(test_domain, Posting) == 0

    def test_child_bearing_commit_persists_parent_and_children(self, test_domain):
        repo = test_domain.repository_for(Register)
        with UnitOfWork():
            register = Register(title="kept")
            register.add_postings(Posting(memo="a"))
            register.add_postings(Posting(memo="b"))
            repo.add(register)

        assert _total(test_domain, Register) == 1
        assert _total(test_domain, Posting) == 2

    def test_cross_table_commit_persists_both(self, test_domain):
        with UnitOfWork():
            test_domain.repository_for(Register).add(Register(title="L"))
            test_domain.repository_for(Wallet).add(Wallet(name="both", balance=1))

        assert _total(test_domain, Register) == 1
        assert _total(test_domain, Wallet, name="both") == 1
