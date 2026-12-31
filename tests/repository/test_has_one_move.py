"""A stored child moved to an occupied single child field replaces the child stored there (#3069)."""

from types import SimpleNamespace

import pytest

from protean import Aggregate, Entity, UnitOfWork
from protean.core import repository
from protean.fields import field
from protean.fields.association import _HasMany, _HasOne
from protean.infra.dao import DAO
from protean.utils.globals import current_domain

from .foreign_keys import recreate_with_foreign_key

_MODULE = "tests.repository.test_has_one_move"


class Address(Entity, part_of="Customer"):
    city: str | None = None
    stamp: "AddressStamp | None" = None
    tags: list["AddressTag"] = field(default_factory=list)


class AddressStamp(Entity, part_of=Address):
    name: str | None = None


class AddressTag(Entity, part_of=Address):
    name: str | None = None


class Customer(Aggregate, fact_events=True):
    front: Address | None = field(default=None, via="front_customer_id")
    back: Address | None = field(default=None, via="back_customer_id")


class Binder(Aggregate, fact_events=True):
    front = _HasOne(f"{_MODULE}.Page", via="front_id")
    back = _HasOne(f"{_MODULE}.Page", via="back_id")
    loose = _HasMany(f"{_MODULE}.Page", via="loose_id")


class Page(Entity, part_of=Binder):
    city: str | None = None
    front_id: str | None = None
    back_id: str | None = None
    loose_id: str | None = None
    stamp: "PageStamp | None" = None
    tags: list["PageTag"] = field(default_factory=list)


class PageStamp(Entity, part_of=Page):
    name: str | None = None


class PageTag(Entity, part_of=Page):
    name: str | None = None


class Shelf(Aggregate):
    box: "Box | None" = None


class Box(Entity, part_of=Shelf):
    front: "Card | None" = field(default=None, via="front_id")
    back: "Card | None" = field(default=None, via="back_id")


class Card(Entity, part_of=Box):
    city: str | None = None


class Order(Aggregate):
    lines: list["Line"] = field(default_factory=list)


class Line(Entity, part_of=Order):
    number: str | None = None
    gift: "Gift | None" = field(default=None, via="gift_line_id")
    extras: list["Gift"] = field(default_factory=list, via="extra_line_id")


class Gift(Entity, part_of=Line):
    name: str | None = None
    label: "Label | None" = None


class Label(Entity, part_of=Gift):
    name: str | None = None


class Tree(Aggregate):
    # The save reaches ``side`` first.
    side: "Node | None" = field(default=None, via="side_id")
    top: "Node | None" = field(default=None, via="tree_id")


class Node(Entity, part_of=Tree):
    name: str | None = None
    inner: "Node | None" = field(default=None, via="up_id")


class Grove(Aggregate):
    # ``_HasOne`` lets two fields hold one child, and an annotated field does not.
    first = _HasOne("Plant", via="first_id")
    second = _HasOne("Plant", via="second_id")
    spare = _HasOne("Plant", via="spare_id")
    loose = _HasMany("Plant", via="loose_id")


class Plant(Entity, part_of=Grove):
    name: str | None = None
    first_id: str | None = None
    second_id: str | None = None
    spare_id: str | None = None
    loose_id: str | None = None
    inner: "Plant | None" = field(default=None, via="up_id")


ANNOTATED = SimpleNamespace(
    root=Customer, child=Address, stamp=AddressStamp, tag=AddressTag
)
DESCRIPTOR = SimpleNamespace(root=Binder, child=Page, stamp=PageStamp, tag=PageTag)

both_forms = pytest.mark.parametrize(
    "form", [ANNOTATED, DESCRIPTOR], ids=["annotated", "descriptor"]
)
both_directions = pytest.mark.parametrize(
    ("source", "target"), [("back", "front"), ("front", "back")]
)

pytestmark = [pytest.mark.database, pytest.mark.usefixtures("db")]


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Customer, Address, AddressStamp, AddressTag):
        test_domain.register(element)
    for element in (Binder, Page, PageStamp, PageTag, Shelf, Box, Card):
        test_domain.register(element)
    for element in (Order, Line, Gift, Label, Tree, Node, Grove, Plant):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.fixture
def writes(monkeypatch):
    """Record each entity that a DAO saves or deletes, and still write it."""
    recorded = []
    original_save, original_delete = DAO.save, DAO.delete

    def save(self, entity_obj, *args, **kwargs):
        recorded.append(("save", entity_obj))
        return original_save(self, entity_obj, *args, **kwargs)

    def delete(self, entity_obj, *args, **kwargs):
        recorded.append(("delete", entity_obj))
        return original_delete(self, entity_obj, *args, **kwargs)

    monkeypatch.setattr(DAO, "save", save)
    monkeypatch.setattr(DAO, "delete", delete)
    return recorded


def _save(root):
    current_domain.repository_for(type(root)).add(root)


def _load(root):
    return current_domain.repository_for(type(root)).get(root.id)


def _stored(cls, attribute="city"):
    rows = current_domain.repository_for(cls)._dao.query.all().items
    return sorted(getattr(row, attribute) for row in rows)


def _child(form, city):
    return form.child(
        city=city, stamp=form.stamp(name=city), tags=[form.tag(name=city)]
    )


def _stored_root(form, *fields):
    """Store a root whose ``fields`` each hold a child with the field's name as its city, and load it."""
    root = form.root(**{name: _child(form, name) for name in fields})
    _save(root)
    return _load(root)


def _move(root, source, target):
    child = getattr(root, source)
    setattr(root, source, None)
    setattr(root, target, child)
    return child


def _city(child):
    return child.city if child is not None else None


def _assert_moved(form, root, source, target):
    """Assert that only the child of ``source`` is stored, in ``target``, with its enclosed entities."""
    assert _stored(form.child) == [source]
    assert _stored(form.stamp, "name") == [source]
    assert _stored(form.tag, "name") == [source]
    loaded = _load(root)
    moved = getattr(loaded, target)
    assert (moved.city, moved.stamp.name) == (source, source)
    assert [tag.name for tag in moved.tags] == [source]
    assert getattr(loaded, source) is None


def _fact_events(root):
    stream = f"{root.meta_.stream_category}-fact-{root.id}"
    return [
        message.to_domain_object()
        for message in current_domain.event_store.read(stream)
    ]


@both_forms
@both_directions
class TestMoveToAnOccupiedField:
    def test_replaced_child_is_deleted_with_its_enclosed_entities(
        self, form, source, target
    ):
        root = _stored_root(form, "front", "back")

        _move(root, source, target)
        _save(root)

        _assert_moved(form, root, source, target)

    def test_save_raises_one_fact_event_and_a_second_save_writes_nothing(
        self, form, source, target, writes
    ):
        root = _stored_root(form, "front", "back")
        version = root._version
        events_before = len(_fact_events(root))

        _move(root, source, target)
        writes.clear()
        _save(root)

        assert len(writes) > 0
        assert root._version == version + 1
        events = _fact_events(root)
        assert len(events) == events_before + 1
        assert _city(getattr(events[-1], target)) == source
        assert getattr(events[-1], source) is None

        writes.clear()
        _save(root)

        assert writes == []
        assert root._version == version + 1
        assert _load(root)._version == version + 1
        assert len(_fact_events(root)) == events_before + 1

    def test_edit_after_the_move_is_stored(self, form, source, target):
        root = _stored_root(form, "front", "back")

        _move(root, source, target).city = "edited"
        _save(root)

        assert _stored(form.child) == ["edited"]
        assert getattr(_load(root), target).city == "edited"


@pytest.mark.transactional
@both_forms
@both_directions
class TestRetryAfterRollback:
    @pytest.mark.parametrize("saves", [1, 2])
    def test_retry_stores_only_the_moved_child(self, form, source, target, saves):
        root = _stored_root(form, "front", "back")
        _move(root, source, target)

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            for _ in range(saves):
                _save(root)
            raise RuntimeError("abort")

        assert _stored(form.child) == ["back", "front"]
        assert _stored(form.stamp, "name") == ["back", "front"]

        _save(root)

        _assert_moved(form, root, source, target)

    def test_retry_after_a_failure_before_the_change_records_are_cleared(
        self, form, source, target, monkeypatch
    ):
        root = _stored_root(form, "front", "back")
        _move(root, source, target)
        original_clear = repository._clear_caches

        def fail_on_root(provider_name, cache_clears):
            if any(entity is root for entity, _ in cache_clears):
                raise RuntimeError("fault before clear")
            original_clear(provider_name, cache_clears)

        with monkeypatch.context() as patched:
            patched.setattr(repository, "_clear_caches", fail_on_root)
            with pytest.raises(RuntimeError, match="fault before clear"):
                _save(root)

        assert root._temp_cache[target].change == "UPDATED"
        assert _stored(form.child) == ["back", "front"]

        _save(root)

        _assert_moved(form, root, source, target)


@both_forms
class TestNothingElseIsDeleted:
    def test_swapped_children_both_stay(self, form):
        root = _stored_root(form, "front", "back")

        front, back = root.front, root.back
        root.front = root.back = None
        root.front, root.back = back, front
        _save(root)

        assert _stored(form.child) == ["back", "front"]
        assert _stored(form.stamp, "name") == ["back", "front"]
        loaded = _load(root)
        assert (loaded.front.city, loaded.back.city) == ("back", "front")

    @both_directions
    def test_move_to_an_empty_field_deletes_nothing(self, form, source, target, writes):
        root = _stored_root(form, source)

        _move(root, source, target)
        writes.clear()
        _save(root)

        assert "save" in {operation for operation, _ in writes}
        assert "delete" not in {operation for operation, _ in writes}
        _assert_moved(form, root, source, target)

        writes.clear()
        _save(root)

        assert writes == []

    def test_child_edited_in_place_is_stored(self, form):
        root = _stored_root(form, "front", "back")

        root.front.city = "edited"
        _save(root)

        assert _stored(form.child) == ["back", "edited"]
        assert _load(root).front.city == "edited"


class TestNeighbouringMoves:
    def _binder(self, **values):
        binder = Binder(
            front=_child(DESCRIPTOR, "front"), back=_child(DESCRIPTOR, "back"), **values
        )
        _save(binder)
        return _load(binder)

    @both_directions
    def test_move_that_clears_the_source_last_keeps_the_moved_child(
        self, source, target
    ):
        binder = self._binder()

        setattr(binder, target, getattr(binder, source))
        setattr(binder, source, None)
        _save(binder)

        _assert_moved(DESCRIPTOR, binder, source, target)

    @both_directions
    def test_child_held_by_both_fields_keeps_its_row(self, source, target):
        binder = self._binder()

        setattr(binder, target, getattr(binder, source))
        _save(binder)

        assert _stored(Page) == [source]
        assert _stored(PageStamp, "name") == [source]
        loaded = _load(binder)
        assert (loaded.front.city, loaded.back.city) == (source, source)

    def test_has_many_child_replaces_the_has_one_child(self):
        binder = self._binder(loose=[_child(DESCRIPTOR, "loose")])

        [page] = binder.loose
        binder.loose.remove(page)
        binder.front = page
        _save(binder)

        assert _stored(Page) == ["back", "loose"]
        assert _stored(PageStamp, "name") == ["back", "loose"]
        loaded = _load(binder)
        assert (loaded.front.city, loaded.back.city) == ("loose", "back")
        assert loaded.loose == []

    def test_replaced_child_added_to_a_has_many_keeps_its_row(self):
        binder = self._binder()

        replaced = binder.front
        _move(binder, "back", "front")
        binder.loose.append(replaced)
        _save(binder)

        assert _stored(Page) == ["back", "front"]
        assert _stored(PageStamp, "name") == ["back", "front"]
        loaded = _load(binder)
        assert (loaded.front.city, loaded.back) == ("back", None)
        assert [page.city for page in loaded.loose] == ["front"]

    def test_entity_of_the_replaced_child_given_to_the_moved_child_is_stored(self):
        binder = self._binder()

        stamp = binder.front.stamp
        moved = _move(binder, "back", "front")
        moved.stamp = stamp
        _save(binder)

        assert _stored(Page) == ["back"]
        assert _stored(PageStamp, "name") == ["front"]
        assert _load(binder).front.stamp.name == "front"

    @both_directions
    def test_move_between_fields_of_an_enclosed_entity(self, source, target):
        shelf = Shelf(box=Box(front=Card(city="front"), back=Card(city="back")))
        _save(shelf)
        shelf = _load(shelf)

        _move(shelf.box, source, target)
        _save(shelf)

        assert _stored(Card) == [source]
        box = _load(shelf).box
        assert getattr(box, target).city == source
        assert getattr(box, source) is None

    @both_directions
    def test_moved_child_whose_row_an_earlier_save_deleted_is_inserted_once(
        self, source, target, writes
    ):
        binder = self._binder()
        page = getattr(binder, source)
        setattr(binder, source, None)
        _save(binder)
        assert page.state_.is_destroyed

        setattr(binder, target, page)
        writes.clear()
        _save(binder)

        assert [op for op, entity in writes if entity is page] == ["save"]
        assert _stored(Page) == [source]
        assert getattr(_load(binder), target).city == source


def _gift(name):
    return Gift(name=name, label=Label(name=name))


def _order(*lines):
    order = Order(
        lines=[Line(number=str(n), **values) for n, values in enumerate(lines, 1)]
    )
    _save(order)
    return _load(order)


def _lines(order):
    return sorted(order.lines, key=lambda line: line.number)


def _gifts(order):
    """Return the gift name and the names of the extras of each stored line."""
    return [
        (line.gift and line.gift.name, sorted(gift.name for gift in line.extras))
        for line in _lines(_load(order))
    ]


def _swap_gifts(one, other):
    first, second = one.gift, other.gift
    one.gift = other.gift = None
    one.gift, other.gift = second, first


class TestMoveBetweenSiblingEntities:
    def test_swapped_children_both_stay(self):
        order = _order({"gift": _gift("g1")}, {"gift": _gift("g2")})

        _swap_gifts(*order.lines)
        _save(order)

        assert _stored(Gift, "name") == ["g1", "g2"]
        assert _stored(Label, "name") == ["g1", "g2"]
        assert _gifts(order) == [("g2", []), ("g1", [])]

    @pytest.mark.transactional
    def test_swap_is_stored_on_a_retry_after_a_rollback(self):
        order = _order({"gift": _gift("g1")}, {"gift": _gift("g2")})
        _swap_gifts(*order.lines)

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _save(order)
            raise RuntimeError("abort")
        assert _gifts(order) == [("g1", []), ("g2", [])]

        _save(order)

        assert _stored(Label, "name") == ["g1", "g2"]
        assert _gifts(order) == [("g2", []), ("g1", [])]

    @pytest.mark.parametrize(("source", "target"), [(0, 1), (1, 0)])
    def test_moved_child_replaces_the_child_of_the_sibling(self, source, target):
        order = _order({"gift": _gift("g1")}, {"gift": _gift("g2")})
        lines = _lines(order)
        moved = lines[source].gift

        lines[source].gift = None
        lines[target].gift = moved
        _save(order)

        assert _stored(Gift, "name") == [moved.name]
        assert _stored(Label, "name") == [moved.name]
        assert _gifts(order)[target] == (moved.name, [])
        assert _gifts(order)[source] == (None, [])

    @pytest.mark.parametrize("source", ["gift", "extras"])
    @pytest.mark.parametrize(("giver", "taker"), [(0, 1), (1, 0)])
    def test_child_moved_to_an_empty_field_of_a_sibling_stays(
        self, source, giver, taker
    ):
        values = [{}, {}]
        gift = _gift("g")
        values[giver] = {source: gift if source == "gift" else [gift]}
        order = _order(*values)
        lines = _lines(order)

        if source == "gift":
            moved, lines[giver].gift = lines[giver].gift, None
        else:
            moved = lines[giver].extras.pop()
        lines[taker].gift = moved
        _save(order)

        assert _stored(Gift, "name") == ["g"]
        assert _stored(Label, "name") == ["g"]
        assert _gifts(order)[taker] == ("g", [])
        assert _gifts(order)[giver] == (None, [])

    @pytest.mark.parametrize("source", ["gift", "extras"])
    @pytest.mark.parametrize(("giver", "taker"), [(0, 1), (1, 0)])
    def test_child_added_to_a_has_many_of_a_sibling_after_a_save_is_stored(
        self, source, giver, taker
    ):
        values = [{}, {}]
        gift = _gift("g")
        values[giver] = {source: gift if source == "gift" else [gift]}
        order = _order(*values)
        lines = _lines(order)

        with UnitOfWork():
            if source == "gift":
                moved, lines[giver].gift = lines[giver].gift, None
            else:
                moved = lines[giver].extras.pop()
            _save(order)
            lines[taker].extras.append(moved)
            _save(order)

        assert _stored(Gift, "name") == ["g"]
        assert _stored(Label, "name") == ["g"]
        assert _gifts(order)[taker] == (None, ["g"])
        assert _gifts(order)[giver] == (None, [])

    def test_swap_with_a_has_many_child_of_a_later_sibling_keeps_both(self):
        one = Line(number="1", gift=_gift("g1"))
        other = Line(number="2", extras=[_gift("g2")])
        # A reload can return the lines in another order.
        order = Order(lines=[one, other])
        _save(order)
        first, [second] = one.gift, other.extras

        other.extras.remove(second)
        one.gift = second
        other.extras.append(first)
        _save(order)

        assert _stored(Gift, "name") == ["g1", "g2"]
        assert _stored(Label, "name") == ["g1", "g2"]
        assert _gifts(order) == [("g2", []), (None, ["g1"])]


class TestReplacedChildTakenByASibling:
    def _lines(self):
        """Load an order with two lines that each hold a gift and an extra."""
        order = _order(
            *({"gift": _gift(f"g{n}"), "extras": [_gift(f"e{n}")]} for n in (1, 2))
        )
        return order, *_lines(order)

    @staticmethod
    def _replace_gift(line):
        """Replace the gift of ``line`` with its extra, and return the replaced gift."""
        replaced, [extra] = line.gift, line.extras
        line.extras.remove(extra)
        line.gift = extra
        return replaced

    @pytest.mark.parametrize("taker_holds_a_gift", [True, False])
    @pytest.mark.parametrize("taker_first", [True, False])
    def test_replaced_child_taken_by_a_sibling_stays(
        self, taker_first, taker_holds_a_gift
    ):
        order, first, second = self._lines()
        giver, taker = (second, first) if taker_first else (first, second)
        if not taker_holds_a_gift:
            taker.gift = None
            _save(order)
        n, other = giver.number, taker.number

        taker.gift = self._replace_gift(giver)
        _save(order)

        kept = f"e{other}"
        assert _stored(Gift, "name") == sorted([f"e{n}", f"g{n}", kept])
        assert _stored(Label, "name") == sorted([f"e{n}", f"g{n}", kept])
        gifts = dict(zip("12", _gifts(order), strict=True))
        assert gifts[n] == (f"e{n}", [])
        assert gifts[other] == (f"g{n}", [kept])

    def test_taken_child_edited_after_its_save_is_stored_by_the_next_save(self):
        order, first, second = self._lines()

        replaced = self._replace_gift(first)
        second.gift = replaced
        _save(order)
        replaced.name = "edited"
        _save(order)

        assert _gifts(order) == [("e1", []), ("edited", ["e2"])]
        assert _stored(Label, "name") == ["e1", "e2", "g1"]

    @pytest.mark.parametrize("taker_first", [True, False])
    def test_entity_of_the_replaced_child_taken_by_a_sibling_stays(self, taker_first):
        order, first, second = self._lines()
        giver, taker = (second, first) if taker_first else (first, second)
        n, other = giver.number, taker.number
        taker.gift.label = None
        _save(order)
        label = giver.gift.label

        giver.gift.label = None
        taker.gift.label = label
        self._replace_gift(giver)
        _save(order)

        assert _stored(Label, "name") == sorted(["e1", "e2", f"g{n}"])
        gifts = {line.number: line.gift for line in _load(order).lines}
        assert gifts[other].label.name == f"g{n}"


class TestMoveToAParentOfAnotherClass:
    @pytest.mark.parametrize(("source", "target"), [("top", "side"), ("side", "top")])
    def test_child_stays_when_its_old_link_is_cleared(self, source, target):
        tree = Tree(**{source: Node(name="x"), target: Node(name="y")})
        _save(tree)
        tree = _load(tree)
        child = getattr(tree, source)

        setattr(tree, source, None)
        getattr(tree, target).inner = child
        setattr(child, "tree_id" if source == "top" else "side_id", None)
        _save(tree)

        assert _stored(Node, "name") == ["x", "y"]
        loaded = _load(tree)
        assert getattr(loaded, source) is None
        parent = getattr(loaded, target)
        assert (parent.name, parent.inner.name) == ("y", "x")


class TestPromotionOfAnEnclosedChild:
    def _promoted(self):
        leaf = Node(name="c")
        tree = Tree(top=Node(name="a", inner=Node(name="b", inner=leaf)))
        _save(tree)
        tree = _load(tree)
        inner = tree.top.inner
        tree.top.inner = None
        tree.top = inner
        return tree

    def test_enclosed_child_replaces_its_parent(self):
        tree = self._promoted()

        _save(tree)

        assert _stored(Node, "name") == ["b", "c"]
        top = _load(tree).top
        assert (top.name, top.inner.name) == ("b", "c")

    def test_enclosed_child_assigned_directly_replaces_its_parent(self):
        tree = Tree(top=Node(name="a", inner=Node(name="b", inner=Node(name="c"))))
        _save(tree)
        tree = _load(tree)
        tree.top = tree.top.inner

        _save(tree)

        assert _stored(Node, "name") == ["b", "c"]
        top = _load(tree).top
        assert (top.name, top.inner.name) == ("b", "c")

    @pytest.mark.transactional
    def test_retry_after_a_rollback_stores_the_promoted_child(self):
        tree = self._promoted()

        with pytest.raises(RuntimeError, match="abort"), UnitOfWork():
            _save(tree)
            raise RuntimeError("abort")
        assert _stored(Node, "name") == ["a", "b", "c"]

        _save(tree)

        assert _stored(Node, "name") == ["b", "c"]
        assert _load(tree).top.name == "b"


@pytest.fixture
def enforced_foreign_key(test_domain):
    """Recreate the ``Node`` table with an enforced foreign key from ``up_id`` to its parent row."""
    recreate_with_foreign_key(test_domain, Node, "up_id")


@pytest.mark.basic_storage
@pytest.mark.usefixtures("enforced_foreign_key")
class TestPromotionWithAnEnforcedForeignKey:
    def _tree(self):
        lower = Node(name="c", inner=Node(name="d"))
        tree = Tree(top=Node(name="a", inner=Node(name="b", inner=lower)))
        _save(tree)
        return _load(tree)

    def test_the_database_refuses_to_delete_a_referenced_row(self):
        tree = self._tree()

        with pytest.raises(Exception, match="(?i)foreign key|reference constraint"):
            current_domain.repository_for(Node)._dao.delete(tree.top)

    @pytest.mark.parametrize("clear_first", [True, False])
    def test_enclosed_child_with_a_new_link_replaces_its_parent(self, clear_first):
        tree = self._tree()
        child = tree.top.inner.inner

        if clear_first:
            tree.top.inner.inner = None
        tree.top.inner = child
        _save(tree)

        assert _stored(Node, "name") == ["a", "c", "d"]
        inner = _load(tree).top.inner
        assert (inner.name, inner.inner.name) == ("c", "d")

    @pytest.mark.parametrize("depth", [1, 2])
    def test_enclosed_child_with_a_cleared_link_replaces_its_ancestor(self, depth):
        tree = self._tree()
        child = tree.top
        for _ in range(depth):
            child = child.inner

        tree.top = child
        child.up_id = None
        _save(tree)

        stored = ["b", "c", "d"][depth - 1 :]
        assert _stored(Node, "name") == stored
        top = _load(tree).top
        assert (top.name, top.inner.name) == tuple(stored[:2])

    def test_child_that_takes_its_old_parent_replaces_it(self):
        tree = self._tree()
        old, child = tree.top, tree.top.inner

        old.inner = None
        tree.top = child
        child.up_id = None
        old.tree_id = None
        child.inner = old
        _save(tree)

        assert _stored(Node, "name") == ["a", "b"]
        top = _load(tree).top
        assert (top.name, top.inner.name) == ("b", "a")

    @pytest.mark.parametrize("held, shared", [("top", "side"), ("side", "top")])
    @pytest.mark.parametrize("depth", [1, 2])
    def test_child_in_two_places_moves_as_a_new_object_replaces_its_ancestor(
        self, held, shared, depth
    ):
        lower = Node(name="c", inner=Node(name="d"))
        middle = Node(name="b", inner=lower)
        kept = middle if depth == 1 else lower
        tree = Tree(**{held: Node(name="a", inner=middle)})
        _save(tree)
        # The row of ``kept`` refers to its parent's row, so it gets the second link later.
        setattr(tree, shared, kept)
        _save(tree)
        tree = _load(tree)

        child = getattr(tree, shared)
        new = Node(id=getattr(tree, held).id, name="n")
        setattr(tree, held, None)
        setattr(tree, shared, new)
        setattr(tree, held, child)
        child.up_id = None
        _save(tree)

        rows = ["b", "c", "d"][depth - 1 :]
        assert _stored(Node, "name") == [*rows, "n"]
        loaded = _load(tree)
        assert getattr(loaded, shared).name == "n"
        moved = getattr(loaded, held)
        assert (moved.name, moved.inner.name) == tuple(rows[:2])

    @pytest.mark.parametrize("held, target", [("first", "second"), ("second", "first")])
    @pytest.mark.parametrize("kept_in", ["spare", "loose"])
    @pytest.mark.parametrize("moves", [True, False])
    def test_child_that_another_field_keeps_outlives_its_replaced_ancestor(
        self, test_domain, held, target, kept_in, moves
    ):
        recreate_with_foreign_key(test_domain, Plant, "up_id")
        child = Plant(name="b", inner=Plant(name="c"))
        grove = Grove(**{held: Plant(name="a", inner=child)})
        _save(grove)
        setattr(child, f"{kept_in}_id", grove.id)
        _save(grove)
        grove = _load(grove)

        child = grove.spare if kept_in == "spare" else grove.loose[0]
        new = Plant(id=getattr(grove, held).id, name="n")
        setattr(grove, held, child if moves else None)
        child.up_id = None
        setattr(grove, target, new)
        _save(grove)

        assert _stored(Plant, "name") == ["b", "c", "n"]
        loaded = _load(grove)
        assert getattr(loaded, target).name == "n"
        kept = loaded.spare if kept_in == "spare" else loaded.loose[0]
        assert (kept.name, kept.inner.name) == ("b", "c")
        assert (getattr(loaded, held) is not None) == moves
