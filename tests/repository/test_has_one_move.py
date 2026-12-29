"""A stored child moved to an occupied ``HasOne`` field replaces the child stored there (#3069)."""

from types import SimpleNamespace

import pytest
from sqlalchemy import ForeignKeyConstraint, event

from protean import Aggregate, Entity, UnitOfWork
from protean.core import repository
from protean.fields import HasMany, HasOne, Identifier, Reference, String, field
from protean.infra.dao import DAO
from protean.utils.globals import current_domain
from tests.shared import provider_adapter

_MODULE = "tests.repository.test_has_one_move"


class Address(Entity, part_of="Customer"):
    city: String()
    stamp = HasOne(f"{_MODULE}.AddressStamp")
    tags = HasMany(f"{_MODULE}.AddressTag")


class AddressStamp(Entity, part_of=Address):
    name: String()


class AddressTag(Entity, part_of=Address):
    name: String()


class Customer(Aggregate, fact_events=True):
    front: Address | None = field(default=None, via="front_customer_id")
    back: Address | None = field(default=None, via="back_customer_id")


class Binder(Aggregate, fact_events=True):
    front = HasOne(f"{_MODULE}.Page", via="front_id")
    back = HasOne(f"{_MODULE}.Page", via="back_id")
    loose = HasMany(f"{_MODULE}.Page", via="loose_id")


class Page(Entity, part_of=Binder):
    city: String()
    front_id: Identifier()
    back_id: Identifier()
    loose_id: Identifier()
    stamp = HasOne(f"{_MODULE}.PageStamp")
    tags = HasMany(f"{_MODULE}.PageTag")


class PageStamp(Entity, part_of=Page):
    name: String()


class PageTag(Entity, part_of=Page):
    name: String()


class Shelf(Aggregate):
    box = HasOne(f"{_MODULE}.Box")


class Box(Entity, part_of=Shelf):
    front = HasOne(f"{_MODULE}.Card", via="front_id")
    back = HasOne(f"{_MODULE}.Card", via="back_id")


class Card(Entity, part_of=Box):
    city: String()
    front_id: Identifier()
    back_id: Identifier()


class Order(Aggregate):
    lines = HasMany(f"{_MODULE}.Line")


class Line(Entity, part_of=Order):
    number: String()
    gift = HasOne(f"{_MODULE}.Gift", via="gift_line_id")
    extras = HasMany(f"{_MODULE}.Gift", via="extra_line_id")


class Gift(Entity, part_of=Line):
    name: String()
    gift_line_id: Identifier()
    extra_line_id: Identifier()
    label = HasOne(f"{_MODULE}.Label")


class Label(Entity, part_of=Gift):
    name: String()


class Tree(Aggregate):
    top = HasOne(f"{_MODULE}.Node", via="tree_id")


class Node(Entity, part_of=Tree):
    name: String()
    tree_id: Identifier()
    up_id: Identifier()
    node = Reference(f"{_MODULE}.Node", referenced_as="up_id")
    inner = HasOne(f"{_MODULE}.Node", via="up_id")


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
    for element in (Order, Line, Gift, Label, Tree, Node):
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
        binder.remove_loose(page)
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
        binder.add_loose(replaced)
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

    def test_swap_with_a_has_many_child_of_a_later_sibling_keeps_both(self):
        one = Line(number="1", gift=_gift("g1"))
        other = Line(number="2", extras=[_gift("g2")])
        # A reload can return the lines in another order.
        order = Order(lines=[one, other])
        _save(order)
        first, [second] = one.gift, other.extras

        other.remove_extras(second)
        one.gift = second
        other.add_extras(first)
        _save(order)

        assert _stored(Gift, "name") == ["g1", "g2"]
        assert _stored(Label, "name") == ["g1", "g2"]
        assert _gifts(order) == [("g2", []), (None, ["g1"])]


class TestMoveBetweenAggregates:
    def _binders(self):
        binders = [
            Binder(front=_child(DESCRIPTOR, f"{n}-front"), back=_child(DESCRIPTOR, n))
            for n in ("p", "q")
        ]
        for binder in binders:
            _save(binder)
        return [_load(binder) for binder in binders]

    def test_swapped_children_both_stay(self):
        one, other = self._binders()
        first, second = one.front, other.front

        one.front = other.front = None
        one.front, other.front = second, first
        _save(one)
        _save(other)

        assert _stored(Page) == ["p", "p-front", "q", "q-front"]
        assert _stored(PageStamp, "name") == ["p", "p-front", "q", "q-front"]
        assert _load(one).front.city == "q-front"
        assert _load(other).front.city == "p-front"

    @pytest.mark.parametrize("target", ["front", "back"])
    @pytest.mark.parametrize("taker_first", [True, False])
    def test_replaced_child_taken_by_another_aggregate_stays(self, target, taker_first):
        one, other = self._binders()
        replaced = one.front

        _move(one, "back", "front")
        setattr(other, target, replaced)
        for binder in (other, one) if taker_first else (one, other):
            _save(binder)

        assert _load(one).front.city == "p"
        assert getattr(_load(other), target).city == "p-front"
        assert _load(one).back is None
        kept = "q" if target == "front" else "q-front"
        assert _stored(Page) == sorted(["p", "p-front", kept])
        assert _stored(PageStamp, "name") == sorted(["p", "p-front", kept])

    def test_taken_child_edited_after_its_save_is_stored_by_the_next_save(self):
        one, other = self._binders()
        replaced = one.front

        _move(one, "back", "front")
        other.front = replaced
        _save(other)
        replaced.city = "edited"
        _save(one)
        _save(other)

        assert _load(other).front.city == "edited"
        assert _load(other).front.stamp.name == "p-front"
        assert _load(one).front.city == "p"

    def test_entity_of_the_replaced_child_taken_by_another_aggregate_stays(self):
        one, other = self._binders()
        stamp = one.front.stamp

        one.front.stamp = None
        other.front.stamp = stamp
        _save(other)
        _move(one, "back", "front")
        _save(one)

        assert _stored(PageStamp, "name") == ["p", "p-front", "q"]
        assert _load(other).front.stamp.name == "p-front"


class TestMoveToAParentOfAnotherClass:
    @pytest.mark.parametrize(
        ("clear_link", "stored"), [(True, ["x", "y"]), (False, ["y"])]
    )
    def test_child_stays_when_its_old_link_is_cleared(self, clear_link, stored):
        old = Tree(top=Node(name="x"))
        new = Tree(top=Node(name="y"))
        _save(old)
        _save(new)
        old, new = _load(old), _load(new)
        child = old.top
        old.top = None
        new.top.inner = child
        if clear_link:
            child.tree_id = None

        _save(new)
        _save(old)

        assert _stored(Node, "name") == stored
        inner = _load(new).top.inner
        assert (inner.name if inner else None) == ("x" if clear_link else None)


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


def _enforce_foreign_keys(connection, _record):
    connection.execute("PRAGMA foreign_keys = ON")


@pytest.fixture
def enforced_foreign_key(test_domain):
    """Recreate the ``Node`` table with an enforced foreign key from ``up_id`` to its parent row."""
    provider = provider_adapter(test_domain, "default")
    engine = getattr(provider, "_engine", None)
    if engine is None:
        pytest.skip("the provider has no foreign keys")
    provider.drop_schema()
    table = test_domain.repository_for(Node)._database_model.__table__
    # SQL Server requires both columns of a foreign key to have the same type.
    table.c.up_id.type = table.c.id.type
    table.append_constraint(ForeignKeyConstraint([table.c.up_id], [table.c.id]))
    if engine.dialect.name == "sqlite":
        event.listen(engine, "connect", _enforce_foreign_keys)
        engine.dispose()
    provider.create_schema()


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
