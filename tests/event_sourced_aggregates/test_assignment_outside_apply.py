import datetime
from uuid import uuid4

import pytest

from protean import Aggregate, Entity, Event, ValueObject, apply, invariant
from protean.exceptions import IncorrectUsageError
from protean.fields import auto, field, timestamp
from protean.fields.association import _linking

OUTSIDE_APPLY = "only an `@apply` method may change it"

# The child that the ``HolderTaken`` handler adds.
TAKEN: dict = {}


class Address(ValueObject):
    city: str | None = field(max_length=50, default=None)


class AccountOpened(Event, part_of="Account"):
    account_id: str
    owner: str


class CardAdded(Event, part_of="Account"):
    account_id: str
    card: str


class AddressSet(Event, part_of="Account"):
    account_id: str
    city: str


class ProfileSet(Event, part_of="Account"):
    account_id: str
    bio: str


class HoldersChanged(Event, part_of="Account"):
    account_id: str
    renamed_to: str
    added: str


class HolderTaken(Event, part_of="Account"):
    account_id: str


class FirstHolderRemoved(Event, part_of="Account"):
    account_id: str


class HolderShared(Event, part_of="Account"):
    account_id: str


class BadgeLent(Event, part_of="Account"):
    account_id: str


class BadgeMoved(Event, part_of="Account"):
    account_id: str
    holder: str


class Account(Aggregate, event_sourced=True):
    account_id: str = auto(identifier=True)
    owner: str | None = field(max_length=50, default=None)
    cards: list[str] = field(default_factory=list)
    opened_at: datetime.datetime = timestamp(on="create")
    address: Address | None = None
    holders: list["Holder"] = field(via="account_account_id", default_factory=list)
    profile: "Profile | None" = field(via="account_account_id", default=None)

    @classmethod
    def open(cls, account_id: str, owner: str) -> "Account":
        account = cls._create_new(account_id=account_id)
        account.raise_(AccountOpened(account_id=account_id, owner=owner))
        return account

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.account_id = event.account_id
        self.owner = event.owner
        self.cards = []
        self.holders.append(Holder(name=event.owner, badges=[Badge(label="new")]))

    @apply
    def card_added(self, event: CardAdded) -> None:
        self.cards.append(event.card)

    @apply
    def address_set(self, event: AddressSet) -> None:
        self.address = Address(city=event.city)

    @apply
    def profile_set(self, event: ProfileSet) -> None:
        self.profile = Profile(bio=event.bio)

    @apply
    def holders_changed(self, event: HoldersChanged) -> None:
        self.holders[0].name = event.renamed_to
        self.holders[0].badges[0].label = event.renamed_to
        added = Holder(name="draft")
        added.name = event.added
        self.holders = [*self.holders, added]

    @apply
    def holder_taken(self, event: HolderTaken) -> None:
        self.holders.append(TAKEN["holder"])

    @apply
    def first_holder_removed(self, event: FirstHolderRemoved) -> None:
        self.holders.remove(self.holders[0])

    @apply
    def holder_shared(self, event: HolderShared) -> None:
        Account(account_id=str(uuid4()), owner="Bob", holders=[self.holders[0]])

    @apply
    def badge_lent(self, event: BadgeLent) -> None:
        holder = Holder(name="borrower", badges=[self.holders[0].badges[0]])
        Account(account_id=str(uuid4()), owner="Bob", holders=[holder])

    @apply
    def badge_moved(self, event: BadgeMoved) -> None:
        badge = self.holders[0].badges[0]
        holder = Holder(name=event.holder)
        self.holders.append(holder)
        holder.badges = [badge]


class Holder(Entity, part_of=Account):
    name: str | None = field(max_length=50, default=None)
    badges: list["Badge"] = field(default_factory=list)


class Badge(Entity, part_of=Holder):
    label: str | None = field(max_length=50, default=None)


class Profile(Entity, part_of=Account):
    bio: str | None = field(max_length=100, default=None)


class Vault(Aggregate, event_sourced=True):
    vault_id: str = auto(identifier=True)
    slots: list["Slot"] = field(via="vault_vault_id", default_factory=list)


class Slot(Entity, part_of=Vault):
    label: str | None = field(max_length=50, default=None)

    @invariant.post
    def label_is_tidy(self) -> None:
        # Wrong on purpose: an invariant that writes a field once the slot
        # has a vault.
        if self.vault_vault_id is not None and self.label == "messy":
            self.label = "tidy"


class Ledger(Aggregate):
    owner: str | None = field(max_length=50, default=None)
    entries: list["Entry"] = field(default_factory=list)


class Entry(Entity, part_of=Ledger):
    note: str | None = field(max_length=50, default=None)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (
        Account,
        Holder,
        Badge,
        Profile,
        AccountOpened,
        CardAdded,
        AddressSet,
        ProfileSet,
        HoldersChanged,
        FirstHolderRemoved,
        HolderTaken,
        BadgeMoved,
        BadgeLent,
        HolderShared,
        Vault,
        Slot,
        Ledger,
        Entry,
    ):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def account() -> Account:
    return Account.open(str(uuid4()), "Ann")


@pytest.fixture
def repository(test_domain, account):
    repository = test_domain.repository_for(Account)
    repository.add(account)
    return repository


class TestAWriteOutsideApplyRaises:
    def test_assignment_keeps_the_value(self, account):
        with pytest.raises(IncorrectUsageError) as exc:
            account.owner = "Bob"

        assert str(exc.value) == (
            "`Account.owner` is a field of an event-sourced aggregate, so only "
            "an `@apply` method may change it. Raise an event and change the "
            "field in the event's `@apply` method."
        )
        assert account.owner == "Ann"

    def test_the_message_names_a_time_field(self, account):
        with pytest.raises(IncorrectUsageError, match="is a time field of an"):
            account.opened_at = datetime.datetime.now(datetime.UTC)

    def test_deletion_keeps_the_value(self, account):
        with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
            del account.owner

        assert account.owner == "Ann"

    def test_an_in_place_change_to_a_list_field_keeps_the_list(self, account):
        account.raise_(CardAdded(account_id=account.account_id, card="visa"))

        with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
            account.cards.append("amex")

        assert account.cards == ["visa"]

    def test_value_object_assignment_keeps_the_value(self, account):
        with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
            account.address = Address(city="Pune")

        assert account.address is None

    def test_value_object_deletion_keeps_the_value(self, account):
        account.raise_(AddressSet(account_id=account.account_id, city="Pune"))

        with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
            del account.address

        assert account.address == Address(city="Pune")

    def test_has_one_assignment_keeps_the_child(self, account):
        with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
            account.profile = Profile(bio="Saver")

        assert account.profile is None

    @pytest.mark.parametrize(
        "change",
        [
            lambda account: setattr(account, "holders", [Holder(name="Bob")]),
            lambda account: account.holders.append(Holder(name="Bob")),
            lambda account: account.holders.remove(account.holders[0]),
        ],
        ids=["assign", "add", "remove"],
    )
    def test_a_has_many_change_keeps_the_children(self, account, change):
        holders_before = list(account.holders)

        with pytest.raises(IncorrectUsageError, match="`Account.holders`"):
            change(account)

        assert account.holders == holders_before

    def test_deleting_a_has_many_field_keeps_the_children(self, account):
        holders_before = list(account.holders)

        with pytest.raises(IncorrectUsageError, match="`Account.holders`"):
            del account.holders

        assert account.holders == holders_before

    def test_a_child_field_assignment_keeps_the_value(self, account):
        holder = account.holders[0]

        with pytest.raises(IncorrectUsageError) as exc:
            holder.name = "Bob"

        assert str(exc.value).startswith(
            "`Holder.name` is a field of an entity of the event-sourced aggregate "
            "`Account`, so only an `@apply` method may change it."
        )
        assert holder.name == "Ann"

    def test_a_child_parent_link_assignment_keeps_the_link(self, account):
        holder = account.holders[0]

        with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
            holder.account_account_id = "another-account"

        assert holder.account_account_id == account.account_id

    def test_a_grandchild_field_assignment_keeps_the_value(self, account):
        badge = account.holders[0].badges[0]

        with pytest.raises(IncorrectUsageError, match="`Badge.label`"):
            badge.label = "gold"

        assert badge.label == "new"

    def test_a_reference_assignment_keeps_the_link(self, account):
        holder = account.holders[0]
        other = Account.open(str(uuid4()), "Bob")

        with pytest.raises(IncorrectUsageError, match="`Holder.account`"):
            holder.account = other

        assert holder.account_account_id == account.account_id

    @pytest.mark.parametrize("name", ["account", "account_account_id"])
    def test_deleting_a_child_link_keeps_the_link(self, account, name):
        holder = account.holders[0]

        with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
            delattr(holder, name)

        assert holder.account_account_id == account.account_id

    def test_an_invariant_write_while_a_child_is_linked_raises(self):
        with pytest.raises(IncorrectUsageError, match="`Slot.label`"):
            Vault(vault_id=str(uuid4()), slots=[Slot(label="messy")])

    def test_an_apply_method_cannot_take_another_aggregates_child(self, account):
        other = Account.open(str(uuid4()), "Bob")
        TAKEN["holder"] = holder = other.holders[0]

        with pytest.raises(IncorrectUsageError) as exc:
            account.raise_(HolderTaken(account_id=account.account_id))

        assert str(exc.value) == (
            "This `Holder` belongs to an `Account`, so it can only be linked "
            "under a parent in that `Account`. In the `@apply` method, add the "
            "new parent to the aggregate first, or build a new `Holder` from "
            "the event's data."
        )

        assert holder._root is other
        assert holder.account_account_id == other.account_id

    def test_an_apply_method_cannot_take_a_child_another_aggregate_removed(
        self, account
    ):
        other = Account.open(str(uuid4()), "Bob")
        TAKEN["holder"] = other.holders[0]
        other.raise_(FirstHolderRemoved(account_id=other.account_id))

        with pytest.raises(IncorrectUsageError, match="belongs to an `Account`"):
            account.raise_(HolderTaken(account_id=account.account_id))

        assert [holder.name for holder in account.holders] == ["Ann"]

    def test_an_apply_method_cannot_give_its_child_to_a_new_aggregate(self, account):
        holder = account.holders[0]

        with pytest.raises(IncorrectUsageError, match="belongs to an `Account`"):
            account.raise_(HolderShared(account_id=account.account_id))

        assert holder._root is account

    def test_an_apply_method_cannot_pass_its_child_through_a_new_parent(self, account):
        badge = account.holders[0].badges[0]

        with pytest.raises(IncorrectUsageError, match="belongs to an `Account`"):
            account.raise_(BadgeLent(account_id=account.account_id))

        assert badge._root is account

    def test_a_new_aggregate_cannot_take_another_aggregates_child(self, account):
        holder = account.holders[0]

        with pytest.raises(IncorrectUsageError, match="belongs to an `Account`"):
            Account(account_id=str(uuid4()), owner="Bob", holders=[holder])

        assert holder._root is account

    def test_a_state_stored_aggregate_cannot_take_another_aggregates_child(self):
        entry = Entry(note="opening")
        ledger = Ledger(owner="Ann", entries=[entry])

        with pytest.raises(IncorrectUsageError) as exc:
            Ledger(owner="Bob", entries=[entry])

        assert str(exc.value) == (
            "This `Entry` belongs to an aggregate object (`Ledger`), so it can "
            "only be linked under a parent in that object. A removed child still "
            "belongs to it. To move the child inside that object, remove it from "
            "its old parent, and add the new parent to the object before the "
            "child. For another object, build a new `Entry` from the values of "
            "this one, and leave out its identity."
        )
        assert entry._root is ledger

    def test_linking_one_child_leaves_the_check_on_for_another(self, account):
        linked = account.holders[0]
        other = Account.open(str(uuid4()), "Bob").holders[0]
        token = _linking.set((linked, "account_account_id"))
        try:
            with pytest.raises(
                IncorrectUsageError, match="`Holder.account_account_id`"
            ):
                other.account_account_id = account.account_id
        finally:
            _linking.reset(token)

        assert other.account_account_id != account.account_id

    def test_a_detached_child_refuses_a_write(self):
        holder = Holder(name="Ann")

        with pytest.raises(IncorrectUsageError, match="`Holder.name`"):
            holder.name = "Bob"

    def test_the_constructor_leaves_the_check_on(self):
        account = Account(
            account_id=str(uuid4()), owner="Ann", holders=[Holder(name="Ann")]
        )

        with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
            account.owner = "Bob"

    def test_a_copy_with_changed_fields_raises(self, account):
        with pytest.raises(IncorrectUsageError, match="`Account.owner`"):
            account.model_copy(update={"owner": "Bob"})

    def test_a_rebuilt_aggregate_refuses_the_write(self, account):
        rebuilt = Account.from_events(account._events)

        with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
            rebuilt.owner = "Bob"

    def test_a_loaded_aggregate_refuses_the_write(self, repository, account):
        loaded = repository.get(account.account_id)

        with pytest.raises(IncorrectUsageError, match=OUTSIDE_APPLY):
            loaded.owner = "Bob"

        assert repository.get(account.account_id).owner == "Ann"


class TestTheseWritesPass:
    def test_the_constructor_sets_fields_and_links_children(self):
        account = Account(
            account_id=str(uuid4()),
            owner="Ann",
            holders=[Holder(name="Ann")],
            profile=Profile(bio="Saver"),
        )

        assert account.owner == "Ann"
        assert account.holders[0].account_account_id == account.account_id
        assert account.profile.bio == "Saver"

    def test_an_apply_method_changes_fields_on_the_live_path(self, account):
        account.raise_(CardAdded(account_id=account.account_id, card="visa"))

        assert account.cards == ["visa"]
        assert [holder.name for holder in account.holders] == ["Ann"]

    def test_replay_changes_fields(self, account):
        account.raise_(CardAdded(account_id=account.account_id, card="visa"))

        rebuilt = Account.from_events(account._events)

        assert rebuilt.owner == "Ann"
        assert rebuilt.cards == ["visa"]
        assert [holder.name for holder in rebuilt.holders] == ["Ann"]

    def test_an_event_change_survives_a_reload(self, repository, account):
        loaded = repository.get(account.account_id)

        loaded.raise_(CardAdded(account_id=loaded.account_id, card="visa"))
        repository.add(loaded)

        assert repository.get(account.account_id).cards == ["visa"]

    def test_apply_methods_change_associations_on_both_paths(self, account):
        account_id = account.account_id
        account.raise_(ProfileSet(account_id=account_id, bio="Saver"))
        account.raise_(
            HoldersChanged(account_id=account_id, renamed_to="Ann B", added="Cy")
        )

        for state in (account, Account.from_events(account._events)):
            assert state.profile.bio == "Saver"
            assert [holder.name for holder in state.holders] == ["Ann B", "Cy"]
            assert state.holders[0].badges[0].label == "Ann B"

        account.raise_(FirstHolderRemoved(account_id=account_id))

        for state in (account, Account.from_events(account._events)):
            assert [holder.name for holder in state.holders] == ["Cy"]

    def test_an_apply_method_moves_a_grandchild_under_a_new_child(self, account):
        account.raise_(BadgeMoved(account_id=account.account_id, holder="Bob"))

        assert [badge.label for badge in account.holders[-1].badges] == ["new"]

    def test_a_snapshot_load_links_the_children(self, test_domain, account):
        repository = test_domain.repository_for(Account)
        account.raise_(ProfileSet(account_id=account.account_id, bio="Saver"))
        repository.add(account)
        assert test_domain.create_snapshot(Account, account.account_id) is True

        loaded = repository.get(account.account_id)

        assert loaded.profile.bio == "Saver"
        assert loaded.holders[0].badges[0].label == "new"
        assert loaded.holders[0].account.account_id == account.account_id
        with pytest.raises(IncorrectUsageError, match="`Holder.name`"):
            loaded.holders[0].name = "Bob"

    def test_a_plain_copy_passes(self, account):
        assert account.model_copy().owner == "Ann"

    def test_a_copy_that_changes_only_metadata_passes(self, account):
        copied = account.model_copy(update={"_last_seen": "today"})

        assert copied.owner == "Ann"

    def test_a_state_stored_aggregate_accepts_direct_writes(self):
        ledger = Ledger(owner="Ann")

        ledger.owner = "Bob"
        ledger.entries.append(Entry(note="opening"))
        ledger.entries[0].note = "first"

        assert ledger.owner == "Bob"
        assert [entry.note for entry in ledger.entries] == ["first"]
