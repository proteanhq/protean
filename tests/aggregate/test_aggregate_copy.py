"""A shallow copy of an aggregate has its own state, root, events and pending changes."""

import copy

import pytest
from pydantic import ValidationError as PydanticValidationError

from protean import Aggregate, Entity, Event, ValueObject
from protean.core.aggregate import apply, atomic_change
from protean.core.entity import invariant
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import auto, field
from protean.utils.globals import current_domain


class BoxPacked(Event, part_of="Box"):
    name: str | None = None


class Item(Entity, part_of="Box"):
    sku: str | None = field(max_length=20, default=None)


class Label(Entity, part_of="Box"):
    text: str | None = field(max_length=20, default=None)
    slips: list["Slip"] = field(default_factory=list)


class Slip(Entity, part_of=Label):
    code: str | None = field(max_length=20, default=None)


class Stamp(Entity, part_of="Box"):
    code: str | None = field(max_length=20, default=None)


class Size(ValueObject):
    width: int | None = None


class Box(Aggregate):
    name: str | None = field(max_length=20, default=None)
    tags: list[str] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    stamps: list[Stamp] = field(default_factory=list)
    label: Label | None = None
    size: Size | None = None

    @invariant.post
    def no_x(self):
        if self.name == "x" or "x" in (self.tags or []):
            raise ValidationError({"name": ["x"]})


class AccountOpened(Event, part_of="Account"):
    account_id: str = field(identifier=True)
    owner: str | None = None


class OwnerRenamed(Event, part_of="Account"):
    account_id: str = field(identifier=True)
    owner: str | None = None


class Account(Aggregate, event_sourced=True):
    account_id: str = auto(identifier=True)
    owner: str | None = None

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
    test_domain.register(Item)
    test_domain.register(Label)
    test_domain.register(Slip)
    test_domain.register(Stamp)
    test_domain.register(Size)
    test_domain.register(BoxPacked)
    test_domain.register(Account)
    test_domain.register(AccountOpened)
    test_domain.register(OwnerRenamed)
    test_domain.init(traverse=False)


@pytest.fixture(
    params=[copy.copy, lambda source: source.model_copy()],
    ids=["copy.copy", "model_copy"],
)
def shallow_copy(request):
    return request.param


@pytest.fixture
def source():
    """Return a saved box that holds one item and a label."""
    return _saved_box()


def _box():
    return Box(
        name="a", tags=["t"], items=[Item(sku="first")], label=Label(text="fragile")
    )


def _saved_box():
    return current_domain.repository_for(Box).add(_box())


def _changed_box():
    box = _saved_box()
    box.name = "b"
    return box


def _deleted_box():
    box = _saved_box()
    current_domain.repository_for(Box)._dao.delete(box)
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
        ("build", "raised"),
        [
            (_box, "is_new"),
            (_saved_box, "is_persisted"),
            (_changed_box, "is_changed"),
            (_deleted_box, "is_destroyed"),
        ],
        ids=["new", "saved", "changed", "deleted"],
    )
    def test_the_copy_has_its_own_state_with_equal_flags(
        self, shallow_copy, build, raised
    ):
        source = build()
        assert getattr(source.state_, raised) is True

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

    def test_a_deep_copy_with_an_update_is_its_own_root_and_owner(self, source):
        copy_ = source.model_copy(update={"name": "b"}, deep=True)

        assert copy_.name == "b"
        assert copy_._root is copy_
        assert copy_._owner is copy_
        assert copy_.items[0] is not source.items[0]
        assert copy_.items[0]._root is copy_
        assert copy_.label._root is copy_

        with pytest.raises(ValidationError):
            copy_.name = "x"
        assert copy_.name == "b"
        assert source.name == "a"

    def test_the_list_of_a_deep_copy_with_an_update_changes_that_copy(self, source):
        copy_ = source.model_copy(update={"name": "b"}, deep=True)
        second = Item(sku="second")

        copy_.items.append(second)

        assert second._root is copy_
        assert _skus(copy_) == ["first", "second"]
        assert copy_.items[1] is second
        assert _skus(source) == ["first"]

    def test_a_copied_child_entity_has_no_root(self, source, shallow_copy):
        child = shallow_copy(source.items[0])

        assert child._root is None
        assert child._owner is None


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

        copy_.items.append(second)
        copy_.items.remove(first)

        assert _skus(copy_) == ["second"]
        assert second._root is copy_
        assert list(copy_._temp_cache["items"].added.values()) == [second]
        assert list(copy_._temp_cache["items"].removed.values()) == [first]
        assert _skus(source) == ["first"]
        assert source._temp_cache["items"].added == {}
        assert source._temp_cache["items"].removed == {}

    def test_adding_to_a_copied_child_leaves_the_source_child(
        self, source, shallow_copy
    ):
        child = source.label
        copied = shallow_copy(child)
        slip = Slip(code="s")

        copied.slips.append(slip)

        assert copied.slips == [slip]
        assert list(copied._temp_cache["slips"].added.values()) == [slip]
        assert child.slips == []
        assert child.state_.is_changed is False

    def test_adding_and_removing_on_the_source_leaves_the_copy(
        self, source, shallow_copy
    ):
        first = source.items[0]
        copy_ = shallow_copy(source)

        source.items.append(Item(sku="second"))
        source.items.remove(first)

        assert _skus(source) == ["second"]
        assert _skus(copy_) == ["first"]
        assert copy_._temp_cache["items"].added == {}
        assert copy_._temp_cache["items"].removed == {}

    def test_a_change_to_a_shared_child_shows_on_both(self, source, shallow_copy):
        copy_ = shallow_copy(source)

        copy_.items[0].sku = "renamed"

        assert _skus(copy_) == ["renamed"]
        assert _skus(source) == ["renamed"]

    def test_adding_a_shared_child_to_the_copy_is_refused(self, source, shallow_copy):
        copy_ = shallow_copy(source)
        shared = source.items[0]
        copy_.items.remove(shared)

        with pytest.raises(IncorrectUsageError, match="This `Item` belongs to"):
            copy_.items.append(shared)

        assert shared._root is source
        assert (_skus(source), _skus(copy_)) == (["first"], [])

    def test_assigning_a_shared_child_to_the_copy_is_refused(
        self, source, shallow_copy
    ):
        copy_ = shallow_copy(source)
        assert source.items[0]._root is source

        with pytest.raises(IncorrectUsageError, match="This `Item` belongs to"):
            copy_.items = [source.items[0]]

        assert source.items[0]._root is source
        assert (_skus(source), _skus(copy_)) == (["first"], ["first"])
        assert source.state_.is_changed is False

    def test_an_event_raised_through_a_shared_child_goes_to_the_source(
        self, source, shallow_copy
    ):
        copy_ = shallow_copy(source)

        copy_.items[0].raise_(BoxPacked(name="from child"))

        assert [e.name for e in source._events] == ["from child"]
        assert copy_._events == []

    def test_a_write_to_a_shared_child_runs_the_invariants_of_the_source(
        self, test_domain, shallow_copy
    ):
        class Crate(Aggregate):
            limit: int
            parts: list["Part"] = field(default_factory=list)

            @invariant.post
            def within_limit(self):
                if any(part.weight > self.limit for part in self.parts):
                    raise ValidationError({"parts": ["too heavy"]})

        test_domain.register(Crate)

        class Part(Entity, part_of=Crate):
            weight: int

        test_domain.register(Part)

        test_domain.init(traverse=False)
        source = Crate(limit=9, parts=[Part(weight=1)])
        copy_ = shallow_copy(source)
        copy_.limit = 2

        copy_.parts[0].weight = 5
        assert copy_.parts[0].weight == 5

        with atomic_change(copy_):
            with pytest.raises(ValidationError) as exc:
                copy_.parts[0].weight = 10
            assert exc.value.messages == {"parts": ["too heavy"]}
            copy_.limit = 9

    @pytest.mark.parametrize("action", ["add", "assign", "write"])
    def test_an_event_sourced_copy_refuses_to_change_a_shared_child(
        self, test_domain, shallow_copy, action
    ):
        class LineChanged(Event, part_of="Cart"):
            cart_id: str | None = None
            action: str | None = None

        class Line(Entity, part_of="Cart"):
            sku: str | None = None

        class Cart(Aggregate, event_sourced=True):
            lines: list[Line] = field(default_factory=list)

            @apply
            def changed(self, event: LineChanged) -> None:
                if event.action == "create":
                    self.id = event.cart_id
                    self.lines.append(Line(sku="first"))
                elif event.action == "add":
                    line = self.lines[0]
                    self.lines.remove(line)
                    self.lines.append(line)
                elif event.action == "assign":
                    self.lines = [self.lines[0]]
                else:
                    self.lines[0].sku = "renamed"

        test_domain.register(Cart)
        test_domain.register(Line)
        test_domain.register(LineChanged)
        test_domain.init(traverse=False)
        source = Cart(id="1")
        source.raise_(LineChanged(cart_id="1", action="create"))

        with pytest.raises(IncorrectUsageError):
            shallow_copy(source).raise_(LineChanged(action=action))
        assert [line.sku for line in source.lines] == ["first"]

        copy.deepcopy(source).raise_(LineChanged(action=action))
        assert [line.sku for line in source.lines] == ["first"]

    @pytest.mark.parametrize("remove_from", ["employees", "contractors"])
    def test_removing_a_child_clears_its_link_when_one_field_is_annotated(
        self, test_domain, shallow_copy, remove_from
    ):
        class Firm(Aggregate):
            employees: list["Clerk"] = field(default_factory=list)
            contractors: list["Clerk"] = field(default_factory=list, via="client_id")

        test_domain.register(Firm)

        class Clerk(Entity, part_of=Firm):
            name: str

        test_domain.register(Clerk)

        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Firm)
        repo.add(Firm(id="1", **{remove_from: [Clerk(name="Al")]}))
        source = repo.get("1")
        clerk = getattr(source, remove_from)[0]
        link = {"employees": "firm_id", "contractors": "client_id"}[remove_from]
        assert getattr(clerk, link) == "1"

        copy_ = shallow_copy(source)
        getattr(copy_, remove_from).remove(clerk)

        assert (clerk.firm_id, clerk.client_id) == (None, None)
        assert getattr(source, remove_from) == [clerk]

        repo.add(source)
        assert getattr(repo.get("1"), remove_from) == []

    def test_removing_a_child_that_two_fields_can_hold_clears_its_link(
        self, test_domain, shallow_copy
    ):
        class Firm(Aggregate):
            employees: list["Clerk"] = field(default_factory=list)
            contractors: list["Clerk"] = field(default_factory=list, via="client_id")

        test_domain.register(Firm)

        class Clerk(Entity, part_of=Firm):
            name: str

        test_domain.register(Clerk)

        test_domain.init(traverse=False)
        repo = test_domain.repository_for(Firm)
        repo.add(Firm(id="1", employees=[Clerk(name="Al")]))
        source = repo.get("1")
        clerk = source.employees[0]
        assert clerk.firm_id == "1"

        copy_ = shallow_copy(source)
        copy_.employees.remove(clerk)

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
        copy_.items.remove(copy_.items[0])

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

    def test_a_child_added_to_the_copy_is_in_the_list_of_the_copy_only(
        self, source, shallow_copy
    ):
        copy_ = shallow_copy(source)
        second = Item(sku="second")
        copy_.items.append(second)

        assert copy_.items[1] is second
        assert _skus(copy_) == ["first", "second"]
        assert _skus(source) == ["first"]

    def test_an_empty_has_one_field_is_separate_on_the_copy(self, source, shallow_copy):
        source.label = None
        copy_ = shallow_copy(source)
        assert copy_.label is None

        copy_.label = Label(text="heavy")

        assert copy_.label.text == "heavy"
        assert source.label is None

    def test_a_saved_copy_stores_the_changes_pending_on_the_source(
        self, test_domain, shallow_copy
    ):
        repo = test_domain.repository_for(Box)
        repo.add(
            Box(
                id="1",
                name="a",
                items=[Item(sku="kept"), Item(sku="removed")],
                label=Label(text="fragile"),
            )
        )
        source = repo.get("1")
        source.items.append(Item(sku="added"))
        source.items.remove(
            next(item for item in source.items if item.sku == "removed")
        )
        source.label = Label(text="heavy")

        repo.add(shallow_copy(source))

        stored = repo.get("1")
        assert sorted(_skus(stored)) == ["added", "kept"]
        assert stored.label.text == "heavy"
        labels = test_domain.repository_for(Label)._dao.query.all().items
        assert [label.text for label in labels] == ["heavy"]

    def test_a_pending_child_is_pending_on_both(self, source, shallow_copy):
        pending = Item(sku="pending")
        source.items.append(pending)
        copy_ = shallow_copy(source)
        assert list(copy_._temp_cache["items"].added.values()) == [pending]

        copy_.items.remove(pending)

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


@pytest.mark.parametrize("deep", [False, True], ids=["shallow", "deep"])
class TestUpdateOfAnAssociation:
    @pytest.mark.parametrize(
        ("name", "value", "advice"),
        [
            (
                "items",
                lambda: [Item(sku="new")],
                "assign `items` or call `items.append(...)` on the copy",
            ),
            ("label", lambda: Label(text="new"), "assign `label` on the copy"),
        ],
        ids=["has-many", "has-one"],
    )
    def test_the_call_raises_and_leaves_the_source_unchanged(
        self, source, deep, name, value, advice
    ):
        item, label = source.items[0], source.label

        with pytest.raises(IncorrectUsageError) as exc:
            source.model_copy(update={name: value()}, deep=deep)

        message = str(exc.value)
        kind = "child list" if "append" in advice else "child entity"
        assert f"`Box.{name}` is a {kind}, so" in message
        assert f"Remove `{name}` from `update`" in message
        assert advice in message
        assert ("append" in message) is (name == "items")
        assert len(source.items) == 1
        assert source.items[0] is item
        assert source.label is label
        for child in (item, label):
            assert child._root is source
            assert child._owner is source
            assert child.state_.is_changed is False
        assert source.state_.is_changed is False
        assert source._temp_cache["items"].added == {}
        assert source._temp_cache["items"].removed == {}
        assert source._temp_cache["label"].change is None

    def test_the_call_keeps_the_pending_changes_of_the_source(self, source, deep):
        first, pending = source.items[0], Item(sku="pending")
        source.items.append(pending)
        source.items.remove(first)

        with pytest.raises(IncorrectUsageError):
            source.model_copy(update={"items": []}, deep=deep)

        assert _skus(source) == ["pending"]
        assert list(source._temp_cache["items"].added.values()) == [pending]
        assert list(source._temp_cache["items"].removed.values()) == [first]

    @pytest.mark.parametrize(
        "update",
        [
            lambda box: {"items": box.items},
            lambda box: {"items": []},
            lambda box: {"items": None},
            lambda box: {"label": box.label},
            lambda box: {"label": None},
            lambda box: {"name": "b", "label": None},
            lambda box: {"label": None, "name": "b"},
        ],
        ids=[
            "same-items",
            "empty-items",
            "no-items",
            "same-label",
            "no-label",
            "simple-field-first",
            "simple-field-last",
        ],
    )
    def test_the_call_raises_for_any_value_of_the_field(self, source, deep, update):
        with pytest.raises(IncorrectUsageError, match="cannot change it"):
            source.model_copy(update=update(source), deep=deep)

        assert source.name == "a"
        assert _skus(source) == ["first"]
        assert source.label.text == "fragile"

    @pytest.mark.parametrize(
        "update", [None, {}, {"name": "b"}], ids=["none", "empty", "simple-field"]
    )
    def test_an_update_without_an_association_keeps_the_children(
        self, source, deep, update
    ):
        copy_ = source.model_copy(update=update, deep=deep)

        assert copy_.name == ("b" if update else "a")
        assert _skus(copy_) == ["first"]
        assert copy_.label.text == "fragile"
        assert (copy_.items[0] is source.items[0]) is (not deep)

    def test_an_update_of_a_value_object_sets_the_value(self, source, deep):
        copy_ = source.model_copy(update={"size": Size(width=3)}, deep=deep)

        assert copy_.size == Size(width=3)
        assert source.size is None
        assert _skus(copy_) == ["first"]

    def test_the_advice_changes_the_children_of_the_copy(self, source, deep):
        copy_ = source.model_copy(update={"name": "b"}, deep=deep)

        copy_.items.append(Item(sku="second"))
        copy_.label = Label(text="heavy")

        assert _skus(copy_) == ["first", "second"]
        assert copy_.label.text == "heavy"
        assert _skus(source) == ["first"]
        assert source.label.text == "fragile"

    def test_the_call_raises_for_a_child_list_and_a_single_child(
        self, test_domain, deep
    ):
        class Purchase(Aggregate):
            lines: list["PurchaseLine"] = field(default_factory=list)
            note: "PurchaseNote | None" = None

        class PurchaseLine(Entity, part_of=Purchase):
            code: str | None = None

        class PurchaseNote(Entity, part_of=Purchase):
            text: str | None = None

        test_domain.register(Purchase)
        test_domain.register(PurchaseLine)
        test_domain.register(PurchaseNote)
        test_domain.init(traverse=False)
        purchase = Purchase(
            lines=[PurchaseLine(code="old")], note=PurchaseNote(text="old")
        )

        with pytest.raises(IncorrectUsageError, match="`Purchase.lines`"):
            purchase.model_copy(update={"lines": []}, deep=deep)
        with pytest.raises(IncorrectUsageError, match="`Purchase.note`"):
            purchase.model_copy(update={"note": None}, deep=deep)

    def test_the_call_raises_for_an_association_of_an_abstract_base(
        self, test_domain, deep
    ):
        class Document(Aggregate, abstract=True):
            pages: list["Page"] = field(default_factory=list)

        class Invoice(Document):
            number: str | None = None

        class Page(Entity, part_of=Invoice):
            text: str | None = None

        test_domain.register(Invoice)
        test_domain.register(Page)
        test_domain.init(traverse=False)
        invoice = Invoice(pages=[Page(text="old")])

        with pytest.raises(IncorrectUsageError, match="`Invoice.pages`"):
            invoice.model_copy(update={"pages": []}, deep=deep)

        assert [page.text for page in invoice.pages] == ["old"]


class TestAssignmentOfExistingChildren:
    def test_a_deep_copy_takes_a_list_of_its_own_children(self, source):
        copy_ = copy.deepcopy(source)

        with pytest.raises(IncorrectUsageError, match="as another object"):
            copy_.items = [*source.items, Item(sku="second")]

        copy_.items = [*copy_.items, Item(sku="second")]

        assert _skus(copy_) == ["first", "second"]
        assert _skus(source) == ["first"]
        assert source.items[0]._root is source

    @pytest.mark.parametrize("deep", [False, True], ids=["shallow", "deep"])
    def test_a_copy_refuses_a_change_of_a_frozen_association(self, test_domain, deep):
        class Receipt(Aggregate):
            rows: list["Row"] = field(default_factory=list, frozen=True)

        class Row(Entity, part_of=Receipt):
            text: str | None = None

        test_domain.register(Receipt)
        test_domain.register(Row)
        test_domain.init(traverse=False)
        copy_ = Receipt(rows=[Row(text="old")]).model_copy(deep=deep)

        with pytest.raises(ValidationError, match="is frozen"):
            copy_.rows = [Row(text="new")]
        with pytest.raises(ValidationError, match="is frozen"):
            copy_.rows.append(Row(text="new"))

        assert [row.text for row in copy_.rows] == ["old"]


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
                copy_.items.append(Item(sku="second"))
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

    def test_a_later_block_on_the_source_leaves_the_children_of_the_copy(
        self, source, shallow_copy
    ):
        copy_ = shallow_copy(source)

        with pytest.raises(ValidationError):
            with atomic_change(source):
                copy_.items.append(Item(sku="second"))
                source.name = "x"

        assert _skus(copy_) == ["first", "second"]
        assert _skus(source) == ["first"]

    def test_an_open_block_on_one_does_not_block_a_save_of_the_other(
        self, test_domain, shallow_copy
    ):
        repo = test_domain.repository_for(Box)
        repo.add(Box(id="1", name="a"))
        source = repo.get("1")
        copy_ = shallow_copy(source)

        with atomic_change(source):
            copy_.name = "b"
            repo.add(copy_)
        assert repo.get("1").name == "b"

        source = repo.get("1")
        copy_ = shallow_copy(source)
        with atomic_change(copy_):
            source.name = "c"
            repo.add(source)
        assert repo.get("1").name == "c"

    def test_a_copy_made_in_a_nested_block_runs_its_own_checks(
        self, source, shallow_copy
    ):
        with atomic_change(source):
            with atomic_change(source):
                copy_ = shallow_copy(source)

                with pytest.raises(ValidationError):
                    copy_.name = "x"

        assert copy_.name == "a"
        with atomic_change(copy_):
            copy_.name = "x"
            copy_.name = "b"
        assert copy_.name == "b"


class TestReplay:
    @pytest.fixture
    def copy_from_replay(self, test_domain, shallow_copy):
        """Return a copy that an ``@apply`` handler made while events replayed."""
        copies = []

        class WalletOpened(Event, part_of="Wallet"):
            wallet_id: str = field(identifier=True)

        class WalletRenamed(Event, part_of="Wallet"):
            wallet_id: str = field(identifier=True)
            name: str | None = None

        class Wallet(Aggregate, event_sourced=True, reserved=("nickname", "cards")):
            wallet_id: str = auto(identifier=True)
            name: str | None = None

            @invariant.pre
            def not_locked(self):
                if self.name == "locked":
                    raise ValidationError({"name": ["is locked"]})

            @apply
            def opened(self, event: WalletOpened) -> None:
                self.wallet_id = event.wallet_id
                self.name = "locked"
                copies.append(shallow_copy(self))

            @apply
            def renamed(self, event: WalletRenamed) -> None:
                self.wallet_id = event.wallet_id
                self.name = event.name

        test_domain.register(Wallet)
        test_domain.register(WalletOpened)
        test_domain.register(WalletRenamed)
        test_domain.init(traverse=False)

        Wallet.from_events([WalletOpened(wallet_id="1")])
        (copy_,) = copies
        return copy_, WalletRenamed(wallet_id="1", name="open")

    def test_an_event_on_the_copy_runs_the_pre_invariants(self, copy_from_replay):
        copy_, renamed = copy_from_replay

        with pytest.raises(ValidationError) as exc:
            copy_.raise_(renamed)

        assert exc.value.messages == {"name": ["is locked"]}
        assert copy_.name == "locked"
        assert copy_._events == []

    def test_a_write_to_a_reserved_name_on_the_copy_raises(self, copy_from_replay):
        copy_, _ = copy_from_replay

        with pytest.raises(PydanticValidationError, match="nickname"):
            copy_.nickname = "w"

        with pytest.raises(AttributeError):
            copy_.add_cards("c")
