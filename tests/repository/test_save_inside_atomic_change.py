"""A save inside an open ``atomic_change`` block raises ``IncorrectUsageError``.

The block checks the aggregate's invariants only when it exits, so a save
inside it would store a state no check has passed.
"""

import pytest

from protean import Aggregate, Entity, Event, Projection
from protean.core.aggregate import apply, atomic_change
from protean.core.entity import invariant
from protean.core.index import Index
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field
from protean.port.database import DatabaseCapabilities


class Note(Entity, part_of="Ledger"):
    body: str | None = field(max_length=50, default=None)


class Ledger(Aggregate):
    updated_by: str | None = field(max_length=50, default=None)
    reviewer: str | None = field(max_length=50, default=None)
    notes: list[Note] = field(default_factory=list)

    @invariant.post
    def updater_is_not_the_reviewer(self):
        if self.updated_by is not None and self.updated_by == self.reviewer:
            raise ValidationError(
                {"_ledger": ["The updater cannot also review the ledger"]}
            )


class Badge(Aggregate, indexes=[Index("code", unique=True)]):
    code: str | None = field(max_length=20, unique=True, default=None)


class LedgerSummary(Projection):
    ledger_id: str = auto(identifier=True)
    reviewer: str | None = field(max_length=50, default=None)


class WalletOpened(Event, part_of="Wallet"):
    wallet_id: str


class OwnerSet(Event, part_of="Wallet"):
    wallet_id: str
    owner: str


class Wallet(Aggregate, event_sourced=True):
    owner: str | None = field(max_length=50, default=None)

    @classmethod
    def open(cls) -> "Wallet":
        wallet = cls()
        wallet.raise_(WalletOpened(wallet_id=wallet.id))
        return wallet

    def set_owner(self, owner: str) -> None:
        self.raise_(OwnerSet(wallet_id=self.id, owner=owner))

    @apply
    def opened(self, event: WalletOpened) -> None:
        self.id = event.wallet_id

    @apply
    def owner_set(self, event: OwnerSet) -> None:
        self.owner = event.owner


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Ledger)
    test_domain.register(Note)
    test_domain.register(Badge)
    test_domain.register(LedgerSummary)
    test_domain.register(Wallet)
    test_domain.register(WalletOpened)
    test_domain.register(OwnerSet)
    test_domain.init(traverse=False)


def _stored_ledger(test_domain) -> Ledger:
    repo = test_domain.repository_for(Ledger)
    ledger = Ledger(updated_by="alice", reviewer="bob")
    repo.add(ledger)
    return repo.get(ledger.id)


def _wallet_messages(test_domain, wallet: Wallet) -> list:
    return test_domain.event_store.read(f"{Wallet.meta_.stream_category}-{wallet.id}")


class TestDaoBackedSaveInsideTheBlock:
    def test_repository_add_raises_and_writes_nothing(self, test_domain):
        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)
        version_before = ledger._version

        with atomic_change(ledger):
            ledger.reviewer = "alice"
            with pytest.raises(IncorrectUsageError) as exc:
                repo.add(ledger)
            ledger.reviewer = "carol"

        assert "`atomic_change`" in str(exc.value)
        assert "`Ledger`" in str(exc.value)
        assert ledger._version == version_before
        assert repo.get(ledger.id).reviewer == "bob"

    def test_the_rejection_escapes_a_block_left_invalid(self, test_domain):
        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)

        with pytest.raises(IncorrectUsageError, match="atomic_change"):
            with atomic_change(ledger):
                ledger.reviewer = ledger.updated_by
                repo.add(ledger)

        assert ledger.reviewer == "bob"
        assert repo.get(ledger.id).reviewer == "bob"

    def test_repository_add_raises_inside_a_unit_of_work(self, test_domain):
        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)

        with UnitOfWork():
            with atomic_change(ledger):
                ledger.reviewer = "alice"
                with pytest.raises(IncorrectUsageError, match="atomic_change"):
                    repo.add(ledger)
                ledger.reviewer = "carol"

        assert repo.get(ledger.id).reviewer == "bob"

    @pytest.mark.parametrize("method", ["save", "save_if_absent"])
    def test_a_direct_dao_save_raises(self, test_domain, method):
        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)
        version_before = ledger._version

        with atomic_change(ledger):
            ledger.reviewer = "alice"
            with pytest.raises(IncorrectUsageError, match="atomic_change"):
                getattr(repo._dao, method)(ledger)
            ledger.reviewer = "carol"

        assert ledger._version == version_before
        assert repo.get(ledger.id).reviewer == "bob"

    def test_a_dao_update_raises(self, test_domain):
        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)

        with atomic_change(ledger):
            with pytest.raises(IncorrectUsageError, match="atomic_change"):
                with pytest.warns(DeprecationWarning):
                    repo._dao.update(ledger, reviewer="carol")
            assert ledger.reviewer == "bob"

        assert repo.get(ledger.id).reviewer == "bob"

    def test_save_if_absent_raises_when_the_provider_checks_the_key_first(
        self, test_domain, monkeypatch
    ):
        repo = test_domain.repository_for(Badge)
        repo.add(Badge(code="gold"))
        monkeypatch.setattr(
            type(repo._dao.provider),
            "capabilities",
            property(lambda self: DatabaseCapabilities.IN_MEMORY),
        )
        badge = Badge(code="gold")

        with atomic_change(badge):
            with pytest.raises(IncorrectUsageError, match="atomic_change"):
                repo._dao.save_if_absent(badge)

    def test_a_dao_update_to_a_taken_unique_value_raises(self, test_domain):
        repo = test_domain.repository_for(Badge)
        repo.add(Badge(code="gold"))
        badge = Badge(code="silver")
        repo.add(badge)

        with atomic_change(badge):
            with pytest.raises(IncorrectUsageError, match="atomic_change"):
                with pytest.warns(DeprecationWarning):
                    repo._dao.update(badge, code="gold")

        assert repo.get(badge.id).code == "silver"

    def test_the_enricher_does_not_run(self, test_domain):
        calls = []

        @test_domain.aggregate_enricher
        def stamp_audit(aggregate):
            if isinstance(aggregate, Ledger):
                calls.append(aggregate.reviewer)
                aggregate.updated_by = "alice"

        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)
        calls.clear()

        with atomic_change(ledger):
            ledger.updated_by = "carol"
            with pytest.raises(IncorrectUsageError):
                repo.add(ledger)

        assert calls == []
        assert ledger.updated_by == "carol"

    def test_the_enricher_does_not_run_on_a_direct_dao_save(self, test_domain):
        calls = []

        @test_domain.aggregate_enricher
        def stamp_audit(aggregate):
            if isinstance(aggregate, Ledger):
                calls.append(aggregate.reviewer)
                aggregate.updated_by = "alice"

        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)
        calls.clear()

        with atomic_change(ledger):
            ledger.updated_by = "carol"
            with pytest.raises(IncorrectUsageError, match="atomic_change"):
                repo._dao.save(ledger)

        assert calls == []
        assert ledger.updated_by == "carol"

    def test_a_removal_only_add_deletes_no_child_row(self, test_domain):
        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)
        ledger.notes.append(Note(body="first"))
        repo.add(ledger)
        ledger = repo.get(ledger.id)

        with atomic_change(ledger):
            ledger.notes.remove(ledger.notes[0])
            with pytest.raises(IncorrectUsageError, match="atomic_change"):
                repo.add(ledger)

        assert [note.body for note in repo.get(ledger.id).notes] == ["first"]

    def test_a_child_save_raises_while_its_root_is_in_a_block(self, test_domain):
        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)
        ledger.notes.append(Note(body="first"))
        repo.add(ledger)
        ledger = repo.get(ledger.id)
        note = ledger.notes[0]

        with atomic_change(ledger):
            note.body = "changed"
            with pytest.raises(IncorrectUsageError, match="`Ledger`"):
                test_domain.repository_for(Note)._dao.save(note)

        assert repo.get(ledger.id).notes[0].body == "first"


class TestEventSourcedSaveInsideTheBlock:
    def test_repository_add_raises_and_stores_no_event(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        wallet = Wallet.open()
        repo.add(wallet)
        wallet = repo.get(wallet.id)
        messages_before = len(_wallet_messages(test_domain, wallet))
        assert messages_before == 1

        with atomic_change(wallet):
            wallet.set_owner("alice")
            with pytest.raises(IncorrectUsageError, match="atomic_change"):
                repo.add(wallet)

        assert len(_wallet_messages(test_domain, wallet)) == messages_before

        repo.add(wallet)

        assert len(_wallet_messages(test_domain, wallet)) == 2
        assert repo.get(wallet.id).owner == "alice"

    def test_repository_add_raises_inside_a_unit_of_work(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        wallet = Wallet.open()
        repo.add(wallet)
        wallet = repo.get(wallet.id)

        with UnitOfWork():
            with atomic_change(wallet):
                wallet.set_owner("alice")
                with pytest.raises(IncorrectUsageError, match="atomic_change"):
                    repo.add(wallet)

        assert len(_wallet_messages(test_domain, wallet)) == 1

    def test_repository_add_raises_with_no_events(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        wallet = Wallet.open()
        repo.add(wallet)
        wallet = repo.get(wallet.id)

        with atomic_change(wallet):
            with pytest.raises(IncorrectUsageError, match="atomic_change"):
                repo.add(wallet)

    def test_repository_add_after_the_block_stores_the_events(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        wallet = Wallet.open()
        repo.add(wallet)
        wallet = repo.get(wallet.id)

        with atomic_change(wallet):
            wallet.set_owner("alice")
            wallet.set_owner("bob")
        repo.add(wallet)

        assert len(_wallet_messages(test_domain, wallet)) == 3
        assert repo.get(wallet.id).owner == "bob"

    def test_a_replayed_aggregate_saves(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        wallet = Wallet.open()
        repo.add(wallet)

        loaded = repo.get(wallet.id)
        loaded.set_owner("alice")
        repo.add(loaded)

        assert repo.get(wallet.id).owner == "alice"


class TestUnitOfWorkCommitInsideTheBlock:
    def test_a_commit_raises_and_stores_no_event(self, test_domain):
        repo = test_domain.repository_for(Wallet)
        uow = UnitOfWork()
        uow.start()
        wallet = Wallet.open()
        repo.add(wallet)

        with atomic_change(wallet):
            wallet.set_owner("alice")
            with pytest.raises(IncorrectUsageError, match="`Wallet`"):
                uow.commit()
            assert uow.in_progress
            assert _wallet_messages(test_domain, wallet) == []

        uow.commit()

        assert len(_wallet_messages(test_domain, wallet)) == 2
        assert repo.get(wallet.id).owner == "alice"

    def test_a_commit_of_another_aggregate_is_not_checked(self, test_domain):
        ledger_repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)
        uow = UnitOfWork()
        uow.start()
        wallet = Wallet.open()
        test_domain.repository_for(Wallet).add(wallet)

        with atomic_change(ledger):
            ledger.reviewer = "carol"
            uow.commit()

        assert len(_wallet_messages(test_domain, wallet)) == 1
        assert ledger_repo.get(ledger.id).reviewer == "bob"


class TestSavesOutsideABlock:
    def test_a_save_after_the_block_exits(self, test_domain):
        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)

        with atomic_change(ledger):
            ledger.reviewer = "alice"
            ledger.updated_by = "carol"
        repo.add(ledger)

        assert repo.get(ledger.id).reviewer == "alice"

    def test_a_save_after_nested_blocks_exit(self, test_domain):
        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)

        with atomic_change(ledger):
            with atomic_change(ledger):
                ledger.reviewer = "carol"
        assert ledger._atomic_snapshots == []
        repo.add(ledger)

        assert repo.get(ledger.id).reviewer == "carol"

    def test_a_save_after_a_block_body_raised(self, test_domain):
        repo = test_domain.repository_for(Ledger)
        ledger = _stored_ledger(test_domain)

        with pytest.raises(RuntimeError, match="body failed"):
            with atomic_change(ledger):
                ledger.reviewer = "carol"
                raise RuntimeError("body failed")
        repo.add(ledger)

        assert repo.get(ledger.id).reviewer == "carol"

    def test_a_projection_save_is_not_checked(self, test_domain):
        repo = test_domain.repository_for(LedgerSummary)
        summary = LedgerSummary(ledger_id="ledger-1", reviewer="bob")
        repo.add(summary)

        assert repo.get("ledger-1").reviewer == "bob"
