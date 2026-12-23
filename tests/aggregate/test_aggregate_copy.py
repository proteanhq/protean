"""A shallow copy of an aggregate has its own state, root, events and pending changes."""

import copy

import pytest

from protean import Aggregate, Entity
from protean.core.aggregate import apply, atomic_change
from protean.core.entity import invariant
from protean.core.event import BaseEvent
from protean.exceptions import ValidationError
from protean.fields import HasMany, HasOne, Identifier, List, String, field


class BoxPacked(BaseEvent):
    name = String()


class Item(Entity):
    sku = String(max_length=20)


class Label(Entity):
    text = String(max_length=20)


class Box(Aggregate):
    name = String(max_length=20)
    tags = List(content_type=String())
    items = HasMany(Item)
    label = HasOne(Label)

    @invariant.post
    def no_x(self):
        if self.name == "x" or "x" in (self.tags or []):
            raise ValidationError({"name": ["x"]})


class AccountOpened(BaseEvent):
    account_id = Identifier(identifier=True)
    owner = String()


class OwnerRenamed(BaseEvent):
    account_id = Identifier(identifier=True)
    owner = String()


class Account(Aggregate):
    account_id = Identifier(identifier=True)
    owner = String()

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.account_id = event.account_id
        self.owner = event.owner

    @apply
    def renamed(self, event: OwnerRenamed) -> None:
        self.owner = event.owner


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Box)
    test_domain.register(Item, part_of=Box)
    test_domain.register(Label, part_of=Box)
    test_domain.register(BoxPacked, part_of=Box)
    test_domain.register(Account, event_sourced=True)
    test_domain.register(AccountOpened, part_of=Account)
    test_domain.register(OwnerRenamed, part_of=Account)
    test_domain.init(traverse=False)


@pytest.fixture(
    params=[copy.copy, lambda source: source.model_copy()],
    ids=["copy.copy", "model_copy"],
)
def shallow_copy(request):
    return request.param


@pytest.fixture
def source():
    """Return a box that holds one item and a label, with everything marked saved."""
    box = Box(
        name="a", tags=["t"], items=[Item(sku="first")], label=Label(text="fragile")
    )
    for changes in box._temp_cache.values():
        changes.clear()
    for entity in (box, box.items[0], box.label):
        entity.state_.mark_saved()
    return box


def _skus(box):
    return [item.sku for item in box.items]


class TestInvariants:
    @pytest.mark.parametrize(
        "write",
        [
            lambda box: setattr(box, "name", "x"),
            lambda box: setattr(box, "tags", ["x"]),
            lambda box: box.tags.append("x"),
        ],
        ids=["assign", "assign-list", "append"],
    )
    def test_an_invalid_write_on_the_copy_raises(self, source, shallow_copy, write):
        copy_ = shallow_copy(source)

        with pytest.raises(ValidationError) as exc:
            write(copy_)

        assert exc.value.messages == {"name": ["x"]}
        assert (copy_.name, copy_.tags) == ("a", ["t"])
        assert (source.name, source.tags) == ("a", ["t"])
        assert source.state_.is_changed is False

    def test_a_valid_write_marks_only_the_copy_changed(self, source, shallow_copy):
        copy_ = shallow_copy(source)

        copy_.name = "b"

        assert copy_.state_.is_changed is True
        assert source.state_.is_changed is False
        assert source.name == "a"

    def test_a_write_on_the_source_leaves_the_copy_unchanged(
        self, source, shallow_copy
    ):
        copy_ = shallow_copy(source)

        source.name = "b"

        assert copy_.name == "a"
        assert copy_.state_.is_changed is False


class TestLifecycleAttributes:
    def test_the_copy_is_its_own_root_and_owner(self, source, shallow_copy):
        copy_ = shallow_copy(source)

        assert copy_._root is copy_
        assert copy_._owner is copy_
        assert source._root is source
        assert source._owner is source

    @pytest.mark.parametrize(
        "mark",
        ["mark_new", "mark_saved", "mark_changed", "mark_destroyed"],
    )
    def test_the_copy_has_its_own_state_with_equal_flags(
        self, source, shallow_copy, mark
    ):
        getattr(source.state_, mark)()

        copy_ = shallow_copy(source)

        assert copy_.state_ is not source.state_
        for flag in ("is_new", "is_persisted", "is_changed", "is_destroyed"):
            assert getattr(copy_.state_, flag) == getattr(source.state_, flag), flag

    def test_the_copy_keeps_the_version_counters(self, source, shallow_copy):
        source._version, source._next_version, source._event_position = 3, 4, 7

        copy_ = shallow_copy(source)

        counters = (copy_._version, copy_._next_version, copy_._event_position)
        assert counters == (3, 4, 7)

    def test_an_update_leaves_the_source_unchanged(self, source):
        copy_ = source.model_copy(update={"name": "b"})

        assert copy_.name == "b"
        assert copy_._root is copy_
        assert copy_._owner is copy_
        assert source.name == "a"
        assert source.state_.is_changed is False

        with pytest.raises(ValidationError):
            copy_.name = "x"

    def test_a_copied_child_entity_keeps_its_root(self, source, shallow_copy):
        child = shallow_copy(source.items[0])

        assert child._root is source
        assert child._owner is source


class TestEvents:
    def test_an_event_belongs_to_the_aggregate_that_raised_it(
        self, source, shallow_copy
    ):
        source.raise_(BoxPacked(name="before"))
        copy_ = shallow_copy(source)

        copy_.raise_(BoxPacked(name="on copy"))
        source.raise_(BoxPacked(name="on source"))

        assert [e.name for e in copy_._events] == ["before", "on copy"]
        assert [e.name for e in source._events] == ["before", "on source"]

    def test_an_event_sourced_copy_applies_its_own_events(self, shallow_copy):
        source = Account.from_events([AccountOpened(account_id="1", owner="Ann")])
        copy_ = shallow_copy(source)

        copy_.raise_(OwnerRenamed(account_id="1", owner="Bob"))

        assert (copy_.owner, copy_._version, copy_._event_position) == ("Bob", 1, 0)
        assert [e.owner for e in copy_._events] == ["Bob"]
        assert (source.owner, source._version, source._event_position) == ("Ann", 0, -1)
        assert source._events == []


class TestChildren:
    def test_the_copy_holds_the_children_of_the_source(self, source, shallow_copy):
        copy_ = shallow_copy(source)

        assert len(copy_.items) == 1
        for copied, original in (
            (copy_.items[0], source.items[0]),
            (copy_.label, source.label),
        ):
            assert copied is original
            assert copied._root is source
            assert copied._owner is source
            assert copied.state_.is_changed is False

    def test_adding_and_removing_on_the_copy_leaves_the_source(
        self, source, shallow_copy
    ):
        first = source.items[0]
        copy_ = shallow_copy(source)
        second = Item(sku="second")

        copy_.add_items(second)
        copy_.remove_items(first)

        assert _skus(copy_) == ["second"]
        assert second._root is copy_
        assert list(copy_._temp_cache["items"].added.values()) == [second]
        assert list(copy_._temp_cache["items"].removed.values()) == [first]
        assert _skus(source) == ["first"]
        assert source._temp_cache["items"].added == {}
        assert source._temp_cache["items"].removed == {}

    def test_adding_and_removing_on_the_source_leaves_the_copy(
        self, source, shallow_copy
    ):
        first = source.items[0]
        copy_ = shallow_copy(source)

        source.add_items(Item(sku="second"))
        source.remove_items(first)

        assert _skus(source) == ["second"]
        assert _skus(copy_) == ["first"]
        assert copy_._temp_cache["items"].added == {}
        assert copy_._temp_cache["items"].removed == {}

    def test_a_change_to_a_shared_child_shows_on_both(self, source, shallow_copy):
        copy_ = shallow_copy(source)

        copy_.items[0].sku = "renamed"

        assert _skus(copy_) == ["renamed"]
        assert _skus(source) == ["renamed"]

    def test_adding_a_shared_child_to_the_copy_moves_its_root(
        self, source, shallow_copy
    ):
        copy_ = shallow_copy(source)
        assert source.items[0]._root is source

        copy_.add_items(source.items[0])

        assert source.items[0]._root is copy_
        assert _skus(source) == ["first"]

    def test_assigning_a_shared_child_to_the_copy_moves_its_root(
        self, source, shallow_copy
    ):
        copy_ = shallow_copy(source)
        assert source.items[0]._root is source

        copy_.items = [source.items[0]]

        assert source.items[0]._root is copy_
        assert _skus(source) == ["first"]
        assert source.state_.is_changed is False

    def test_removing_a_child_that_two_fields_can_hold_clears_its_link(
        self, test_domain, shallow_copy
    ):
        @test_domain.aggregate
        class Firm(Aggregate):
            employees: list["Clerk"] = field(default_factory=list)
            contractors: list["Clerk"] = field(default_factory=list, via="client_id")

        @test_domain.entity(part_of=Firm)
        class Clerk(Entity):
            name: str

        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Firm)
        repo.add(Firm(id="1", employees=[Clerk(name="Al")]))
        source = repo.get("1")
        clerk = source.employees[0]
        assert clerk.firm_id == "1"

        copy_ = shallow_copy(source)
        copy_.remove_employees(clerk)

        assert copy_.employees == []
        assert source.employees == [clerk]
        assert clerk.firm_id is None

        repo.add(source)
        assert repo.get("1").employees == []

    def test_removing_a_child_from_a_deep_copy_leaves_the_child_of_the_source(
        self, test_domain
    ):
        repo = test_domain.repository_for(Box)
        repo.add(Box(id="1", name="a", items=[Item(sku="first")]))
        source = repo.get("1")
        assert _skus(source) == ["first"]

        copy_ = copy.deepcopy(source)
        copy_.remove_items(copy_.items[0])

        assert copy_.items == []
        assert _skus(source) == ["first"]
        assert source.items[0].state_.is_changed is False

    def test_replacing_the_has_one_child_of_the_copy_leaves_the_source(
        self, source, shallow_copy
    ):
        label = source.label
        copy_ = shallow_copy(source)

        copy_.label = Label(text="heavy")

        assert copy_.label.text == "heavy"
        assert copy_._temp_cache["label"].old_value is label
        assert source.label is label
        assert source._temp_cache["label"].change is None

    def test_the_lookup_helpers_of_the_copy_read_its_own_children(
        self, source, shallow_copy
    ):
        copy_ = shallow_copy(source)
        second = Item(sku="second")
        copy_.add_items(second)

        assert copy_.get_one_from_items(sku="second") is second
        assert copy_.filter_items(sku="second") == [second]
        assert source.filter_items(sku="second") == []

    def test_a_pending_child_is_pending_on_both(self, source, shallow_copy):
        pending = Item(sku="pending")
        source.add_items(pending)
        copy_ = shallow_copy(source)

        copy_.remove_items(pending)

        assert copy_._temp_cache["items"].added == {}
        assert list(source._temp_cache["items"].added.values()) == [pending]
        assert _skus(source) == ["first", "pending"]

    def test_copying_does_not_load_an_association(self, test_domain, shallow_copy):
        repo = test_domain.repository_for(Box)
        repo.add(Box(id="1", name="a", items=[Item(sku="first")]))
        source = repo.get("1")
        source.state_.fields_cache.clear()

        copy_ = shallow_copy(source)

        assert source.state_.fields_cache == {}
        assert copy_.state_.fields_cache == {}
        assert _skus(copy_) == ["first"]
        assert source.state_.fields_cache == {}


class TestAtomicChange:
    def test_an_open_block_does_not_cover_the_copy(self, source, shallow_copy):
        with atomic_change(source):
            copy_ = shallow_copy(source)
            source.name = "x"

            with pytest.raises(ValidationError):
                copy_.name = "x"
            source.name = "b"

        with pytest.raises(ValidationError):
            copy_.name = "x"
        assert copy_.name == "a"
        assert source.name == "b"

    def test_a_child_added_to_the_copy_stays_when_the_block_fails(
        self, source, shallow_copy
    ):
        with pytest.raises(ValidationError):
            with atomic_change(source):
                copy_ = shallow_copy(source)
                copy_.add_items(Item(sku="second"))
                source.name = "x"

        assert _skus(copy_) == ["first", "second"]
        assert _skus(source) == ["first"]

    def test_undoing_a_block_leaves_the_children_of_the_copy(
        self, source, shallow_copy
    ):
        with pytest.raises(ValidationError):
            with atomic_change(source):
                # The rollback refills the list the source held at block entry.
                source.items.append(Item(sku="second"))
                copy_ = shallow_copy(source)
                source.name = "x"

        assert _skus(source) == ["first"]
        assert _skus(copy_) == ["first", "second"]
