"""A save inside an open ``atomic_change`` block raises ``IncorrectUsageError``.

The block checks the aggregate's invariants only when it exits, so a save
inside it would store a state no check has passed. A save inside a ``post``
invariant that runs on exit raises too, because a later check can still refuse
the change.
"""

import copy
from datetime import datetime

import pytest

from protean import Aggregate, Entity, Event, Projection
from protean.core.aggregate import apply, atomic_change
from protean.core.entity import invariant
from protean.core.index import Index
from protean.core.unit_of_work import UnitOfWork
from protean.exceptions import (
    IncorrectUsageError,
    ObjectNotFoundError,
    ValidationError,
)
from protean.fields import auto, field, timestamp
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


# Each item is a function that every ``post`` invariant run of an ``Order``, a
# ``Parcel`` or a ``Purse`` calls with the aggregate.
exit_hooks = []
# Each item is a function that every ``post`` invariant run of an ``Item`` calls
# with the item.
child_exit_hooks = []
# Each item is a function that every ``pre`` invariant run of an ``Order`` calls.
entry_hooks = []


@pytest.fixture
def hook_runs():
    """Empty the hooks around the test, and return the list of their runs."""
    hook_lists = (exit_hooks, child_exit_hooks, entry_hooks)
    for hooks in hook_lists:
        hooks.clear()
    yield []
    for hooks in hook_lists:
        hooks.clear()


class Item(Entity, part_of="Order"):
    qty: int = 1

    @invariant.post
    def run_child_exit_hooks(self):
        for hook in child_exit_hooks:
            hook(self)


class Order(Aggregate):
    note: str | None = field(max_length=50, default=None)
    items: list[Item] = field(default_factory=list)

    @invariant.pre
    def run_entry_hooks(self):
        for hook in entry_hooks:
            hook(self)

    @invariant.post
    def run_exit_hooks(self):
        for hook in exit_hooks:
            hook(self)


class Parcel(Aggregate):
    note: str | None = field(max_length=50, default=None)
    updated_at: datetime = timestamp(on="save")

    @invariant.post
    def run_exit_hooks(self):
        for hook in exit_hooks:
            hook(self)


class PurseOpened(Event, part_of="Purse"):
    purse_id: str


class PurseFilled(Event, part_of="Purse"):
    purse_id: str
    amount: int


class PurseGifted(Event, part_of="Purse"):
    purse_id: str
    amount: int


class Purse(Aggregate, event_sourced=True):
    balance: int = 0

    @invariant.post
    def run_exit_hooks(self):
        for hook in exit_hooks:
            hook(self)

    @classmethod
    def open(cls) -> "Purse":
        purse = cls()
        purse.raise_(PurseOpened(purse_id=purse.id))
        return purse

    def fill(self, amount: int) -> None:
        self.raise_(PurseFilled(purse_id=self.id, amount=amount))

    @apply
    def opened(self, event: PurseOpened) -> None:
        self.id = event.purse_id

    @apply
    def filled(self, event: PurseFilled) -> None:
        self.balance += event.amount

    @apply
    def gifted(self, event: PurseGifted) -> None:
        self.id = event.purse_id
        self.balance += event.amount


class TestSaveInsideAPostInvariantOfTheBlockExit:
    @pytest.fixture(autouse=True)
    def register_exit_elements(self, test_domain, register_elements, hook_runs):
        for element in (
            Order,
            Item,
            Parcel,
            Purse,
            PurseOpened,
            PurseFilled,
            PurseGifted,
        ):
            test_domain.register(element)
        test_domain.init(traverse=False)

    @pytest.fixture
    def order(self, test_domain):
        repo = test_domain.repository_for(Order)
        order = Order(items=[Item(qty=1)])
        repo.add(order)
        return repo.get(order.id)

    @pytest.fixture
    def purse(self, test_domain):
        repo = test_domain.repository_for(Purse)
        purse = Purse.open()
        repo.add(purse)
        return repo.get(purse.id)

    @staticmethod
    def _messages(test_domain, purse):
        return test_domain.event_store.read(f"{Purse.meta_.stream_category}-{purse.id}")

    @staticmethod
    def _assert_stored(test_domain, order, note, qty):
        # A load runs the ``post`` invariants too.
        exit_hooks.clear()
        stored = test_domain.repository_for(Order).get(order.id)
        assert stored.note == note
        assert [item.qty for item in stored.items] == [qty]

    @pytest.mark.parametrize("in_uow", [False, True])
    @pytest.mark.parametrize("refuses", [False, True])
    def test_the_save_raises_and_the_block_is_undone(
        self, test_domain, order, hook_runs, refuses, in_uow
    ):
        def save(aggregate):
            hook_runs.append("save")
            exit_hooks.clear()
            aggregate.items[0].qty = 5
            test_domain.repository_for(Order).add(aggregate)
            if refuses:
                raise ValidationError({"_entity": ["refused"]})

        def change():
            exit_hooks.append(save)
            with pytest.raises(IncorrectUsageError, match="`Order`.*an invariant"):
                with atomic_change(order):
                    order.note = "x"

        if in_uow:
            with UnitOfWork():
                change()
        else:
            change()

        assert hook_runs == ["save"]
        assert order.note is None
        assert order.items[0].qty == 1
        self._assert_stored(test_domain, order, None, 1)

    def test_a_commit_raises_and_the_unit_of_work_stays_in_progress(
        self, test_domain, order, hook_runs
    ):
        def commit(aggregate):
            hook_runs.append("commit")
            uow.commit()

        uow = UnitOfWork()
        uow.start()
        order.note = "before"
        test_domain.repository_for(Order).add(order)

        exit_hooks.append(commit)
        with pytest.raises(IncorrectUsageError, match="`Order`.*an invariant"):
            with atomic_change(order):
                order.note = "x"
        exit_hooks.clear()

        assert hook_runs == ["commit"]
        assert uow.in_progress
        assert order.note == "before"

        uow.commit()
        self._assert_stored(test_domain, order, "before", 1)

    @pytest.mark.parametrize("refuses", [False, True])
    def test_raise_restores_the_aggregate_and_stores_no_event(
        self, test_domain, purse, hook_runs, refuses
    ):
        def save(aggregate):
            hook_runs.append("save")
            test_domain.repository_for(Purse).add(aggregate)
            if refuses:
                raise ValidationError({"_entity": ["refused"]})

        version, position = purse._version, purse._event_position
        exit_hooks.append(save)
        with pytest.raises(IncorrectUsageError, match="`Purse`.*an invariant"):
            purse.fill(10)
        exit_hooks.clear()

        assert hook_runs == ["save"]
        assert purse.balance == 0
        assert purse._events == []
        assert purse._version == version
        assert purse._event_position == position
        assert len(self._messages(test_domain, purse)) == 1
        assert test_domain.repository_for(Purse).get(purse.id).balance == 0

    def test_a_commit_raises_inside_an_invariant_that_raise_runs(
        self, test_domain, purse, hook_runs
    ):
        def commit(aggregate):
            hook_runs.append("commit")
            uow.commit()

        uow = UnitOfWork()
        uow.start()
        purse.fill(1)
        test_domain.repository_for(Purse).add(purse)

        exit_hooks.append(commit)
        with pytest.raises(IncorrectUsageError, match="`Purse`.*an invariant"):
            purse.fill(10)
        exit_hooks.clear()

        assert hook_runs == ["commit"]
        assert uow.in_progress
        assert purse.balance == 1

        uow.commit()
        assert len(self._messages(test_domain, purse)) == 2
        assert test_domain.repository_for(Purse).get(purse.id).balance == 1

    # The copies are the ones the first-event checks build. An aggregate that
    # differs from a blank one gets the handler, and so a copy, twice.
    @pytest.mark.parametrize(("values", "copies"), [({}, 1), ({"balance": 3}, 2)])
    def test_the_first_event_is_not_stored(
        self, test_domain, hook_runs, values, copies
    ):
        def save(aggregate):
            hook_runs.append("live" if aggregate is purse else "copy")
            test_domain.repository_for(Purse).add(aggregate)
            hook_runs.append("accepted")

        purse = Purse(**values)
        exit_hooks.append(save)
        with pytest.raises(IncorrectUsageError, match="`Purse`.*an invariant"):
            purse.raise_(PurseOpened(purse_id=purse.id))

        assert hook_runs == ["copy", "accepted"] * copies + ["live"]
        assert purse._events == []
        assert self._messages(test_domain, purse) == []

    @pytest.mark.parametrize("values", [{}, {"balance": 3}])
    @pytest.mark.parametrize("refuses", [False, True])
    def test_a_save_of_the_first_event_copy_stores_nothing(
        self, test_domain, hook_runs, values, refuses
    ):
        def save_once(aggregate):
            exit_hooks.clear()
            assert aggregate is not purse
            test_domain.repository_for(Purse).add(aggregate)
            hook_runs.append("accepted")
            if refuses:
                raise ValidationError({"_entity": ["refused"]})

        purse = Purse(**values)
        exit_hooks.append(save_once)
        if refuses:
            with pytest.raises(ValidationError, match="refused"):
                purse.raise_(PurseOpened(purse_id=purse.id))
        else:
            purse.raise_(PurseOpened(purse_id=purse.id))

        assert hook_runs == ["accepted"]
        assert len(purse._events) == (0 if refuses else 1)
        assert self._messages(test_domain, purse) == []

    @pytest.mark.parametrize("refuses", [False, True])
    def test_a_save_of_the_first_event_copy_stores_an_event_raised_on_the_copy(
        self, test_domain, hook_runs, refuses
    ):
        def raise_and_save(aggregate):
            exit_hooks.clear()
            assert aggregate is not purse
            aggregate.raise_(PurseGifted(purse_id=aggregate.id, amount=5))
            test_domain.repository_for(Purse).add(aggregate)
            hook_runs.append("accepted")
            if refuses:
                raise ValidationError({"_entity": ["refused"]})

        purse = Purse()
        exit_hooks.append(raise_and_save)
        if refuses:
            with pytest.raises(ValidationError, match="refused"):
                purse.raise_(PurseOpened(purse_id=purse.id))
        else:
            purse.raise_(PurseOpened(purse_id=purse.id))

        assert hook_runs == ["accepted"]
        assert len(purse._events) == (0 if refuses else 1)
        assert [
            message.metadata.headers.type
            for message in self._messages(test_domain, purse)
        ] == [PurseGifted.__type__]

    def test_a_save_in_the_exit_check_of_a_child_raises(
        self, test_domain, order, hook_runs
    ):
        def save_root(item):
            hook_runs.append("save")
            test_domain.repository_for(Order).add(item._root)

        child_exit_hooks.append(save_root)
        with pytest.raises(IncorrectUsageError, match="`Order`.*an invariant"):
            with atomic_change(order):
                order.note = "x"
                order.items[0].qty = 5
        child_exit_hooks.clear()

        assert hook_runs == ["save"]
        assert order.note is None
        assert order.items[0].qty == 1
        self._assert_stored(test_domain, order, None, 1)

    def test_the_rejection_from_a_nested_block_replaces_the_outer_exit_error(
        self, test_domain, order, hook_runs
    ):
        def save_then_refuse(aggregate):
            if not hook_runs:
                hook_runs.append("save")
                test_domain.repository_for(Order).add(aggregate)
            hook_runs.append("refuse")
            raise ValidationError({"_entity": ["refused"]})

        exit_hooks.append(save_then_refuse)
        with pytest.raises(IncorrectUsageError, match="`Order`.*an invariant"):
            with atomic_change(order):
                order.note = "outer"
                with atomic_change(order):
                    order.note = "inner"

        assert hook_runs == ["save", "refuse"]
        assert order.note is None
        self._assert_stored(test_domain, order, None, 1)

    def test_a_nested_block_refuses_the_save_and_the_outer_block_continues(
        self, test_domain, order, hook_runs
    ):
        def link_and_save(aggregate):
            hook_runs.append("save")
            exit_hooks.clear()
            aggregate.items.append(child)
            test_domain.repository_for(Order).add(aggregate)

        child = Item(qty=7)
        with atomic_change(order):
            order.note = "outer"
            exit_hooks.append(link_and_save)
            with pytest.raises(IncorrectUsageError, match="an invariant"):
                with atomic_change(order):
                    order.note = "inner"

            assert hook_runs == ["save"]
            assert order.note == "outer"
            assert [item.qty for item in order.items] == [1]
            assert child._root is None

        test_domain.repository_for(Order).add(order)
        self._assert_stored(test_domain, order, "outer", 1)

    def test_a_block_in_a_pre_invariant_keeps_the_write_around_it_open(
        self, test_domain, order, hook_runs
    ):
        def link_and_refuse(aggregate):
            hook_runs.append("linked")
            entry_hooks.clear()
            with atomic_change(aggregate):
                aggregate.note = "inner"
            aggregate.items.append(child)
            raise ValidationError({"_entity": ["refused"]})

        child = Item(qty=7)
        entry_hooks.append(link_and_refuse)
        with pytest.raises(ValidationError, match="refused"):
            order.note = "x"

        assert hook_runs == ["linked"]
        assert order.note is None
        assert [item.qty for item in order.items] == [1]
        assert child._root is None

        test_domain.repository_for(Order).add(order)
        self._assert_stored(test_domain, order, None, 1)

    def test_a_save_in_the_exit_check_of_an_enricher_raises_and_stores_no_row(
        self, test_domain, hook_runs
    ):
        def save(aggregate):
            hook_runs.append("save")
            exit_hooks.clear()
            test_domain.repository_for(Order).add(aggregate)

        @test_domain.aggregate_enricher
        def stamp_note(aggregate):
            aggregate.note = "enriched"

        order = Order(items=[Item(qty=1)])
        exit_hooks.append(save)
        with pytest.raises(IncorrectUsageError, match="`Order`.*an invariant"):
            test_domain.repository_for(Order).add(order)

        assert hook_runs == ["save"]
        assert order.note is None
        with pytest.raises(ObjectNotFoundError):
            test_domain.repository_for(Order).get(order.id)

    def test_a_save_in_the_exit_check_of_the_timestamp_refresh_raises(
        self, test_domain, hook_runs
    ):
        def save(aggregate):
            hook_runs.append("save")
            test_domain.repository_for(Parcel).add(aggregate)

        repo = test_domain.repository_for(Parcel)
        parcel = Parcel()
        repo.add(parcel)
        stored_at = parcel.updated_at

        parcel.note = "x"
        exit_hooks.append(save)
        with pytest.raises(IncorrectUsageError, match="`Parcel`.*an invariant"):
            repo.add(parcel)
        exit_hooks.clear()

        assert hook_runs == ["save"]
        assert parcel.updated_at == stored_at
        assert repo.get(parcel.id).note is None

    def test_the_rejection_replaces_the_error_of_the_body(
        self, test_domain, order, hook_runs
    ):
        def save(aggregate):
            hook_runs.append("save")
            test_domain.repository_for(Order).add(aggregate)

        exit_hooks.append(save)
        with pytest.raises(IncorrectUsageError, match="an invariant"):
            with atomic_change(order):
                order.note = "x"
                raise RuntimeError("body failed")

        assert hook_runs == ["save"]
        assert order.note is None
        self._assert_stored(test_domain, order, None, 1)

    @pytest.mark.parametrize("target", ["aggregate", "child"])
    def test_a_direct_dao_save_raises(self, test_domain, order, hook_runs, target):
        def save(aggregate):
            hook_runs.append("save")
            if target == "aggregate":
                test_domain.repository_for(Order)._dao.save(aggregate)
            else:
                test_domain.repository_for(Item)._dao.save(aggregate.items[0])

        exit_hooks.append(save)
        with pytest.raises(IncorrectUsageError, match="`Order`.*an invariant"):
            with atomic_change(order):
                order.note = "x"
                order.items[0].qty = 5
        exit_hooks.clear()

        assert hook_runs == ["save"]
        self._assert_stored(test_domain, order, None, 1)

    def test_an_invariant_that_catches_the_rejection_keeps_the_block(
        self, test_domain, order, hook_runs
    ):
        def save(aggregate):
            with pytest.raises(IncorrectUsageError, match="an invariant"):
                test_domain.repository_for(Order).add(aggregate)
            hook_runs.append("caught")

        exit_hooks.append(save)
        with atomic_change(order):
            order.note = "x"

        assert hook_runs == ["caught"]
        assert order.note == "x"
        self._assert_stored(test_domain, order, None, 1)

    def test_a_child_linked_by_the_invariant_is_unlinked(
        self, test_domain, order, hook_runs
    ):
        def link_and_save(aggregate):
            hook_runs.append("save")
            exit_hooks.clear()
            aggregate.items.append(child)
            test_domain.repository_for(Order).add(aggregate)

        child = Item(qty=7)
        exit_hooks.append(link_and_save)
        with pytest.raises(IncorrectUsageError, match="an invariant"):
            with atomic_change(order):
                order.note = "x"

        assert hook_runs == ["save"]
        assert [item.qty for item in order.items] == [1]
        assert child._root is None
        assert child.state_.is_new

        test_domain.repository_for(Order).add(order)
        self._assert_stored(test_domain, order, None, 1)

    def test_a_save_after_the_block_passed(self, test_domain, order, hook_runs):
        exit_hooks.append(lambda aggregate: hook_runs.append("checked"))
        with atomic_change(order):
            order.note = "x"
        assert hook_runs == ["checked"]

        test_domain.repository_for(Order).add(order)

        self._assert_stored(test_domain, order, "x", 1)

    @pytest.mark.parametrize(
        "error", [IncorrectUsageError, ValidationError, KeyboardInterrupt]
    )
    def test_a_save_after_the_exit_check_failed(
        self, test_domain, order, hook_runs, error
    ):
        def fail(aggregate):
            hook_runs.append("failed")
            if error is IncorrectUsageError:
                test_domain.repository_for(Order).add(aggregate)
            raise error({"_entity": ["refused"]})

        exit_hooks.append(fail)
        with pytest.raises(error):
            with atomic_change(order):
                order.note = "x"
        exit_hooks.clear()
        assert hook_runs == ["failed"]
        assert order.note is None

        order.note = "y"
        test_domain.repository_for(Order).add(order)

        self._assert_stored(test_domain, order, "y", 1)

    def test_a_save_of_another_aggregate_is_stored(self, test_domain, order, hook_runs):
        def save_ledger(aggregate):
            hook_runs.append("save")
            test_domain.repository_for(Ledger).add(ledger)

        ledger = Ledger(updated_by="alice", reviewer="bob")
        exit_hooks.append(save_ledger)
        with atomic_change(order):
            order.note = "x"

        assert hook_runs == ["save"]
        assert order.note == "x"
        assert test_domain.repository_for(Ledger).get(ledger.id).reviewer == "bob"

    def test_a_deep_copy_made_in_the_invariant_can_be_saved(
        self, test_domain, order, hook_runs
    ):
        exit_hooks.append(lambda aggregate: hook_runs.append(copy.deepcopy(aggregate)))
        with atomic_change(order):
            order.note = "x"
        exit_hooks.clear()
        assert len(hook_runs) == 1

        test_domain.repository_for(Order).add(hook_runs[0])

        self._assert_stored(test_domain, order, "x", 1)
