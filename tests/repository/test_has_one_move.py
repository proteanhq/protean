"""A stored child moved to an occupied ``HasOne`` field replaces the child stored there (#3069)."""

from types import SimpleNamespace

import pytest

from protean import Aggregate, Entity, UnitOfWork
from protean.core import repository
from protean.fields import HasMany, HasOne, Identifier, String, field
from protean.infra.dao import DAO
from protean.utils.globals import current_domain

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
