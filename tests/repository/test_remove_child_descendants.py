"""Removing a child entity first deletes the stored entities under it, at every depth (#2371)."""

import re

import pytest

from protean import Aggregate, Entity
from protean.core.unit_of_work import UnitOfWork
from protean.fields import field
from protean.infra.dao import DAO
from protean.integrations.pytest import capture_queries
from protean.utils.globals import current_domain
from tests.shared import provider_adapter

_MODULE = "tests.repository.test_remove_child_descendants"


class Order(Aggregate):
    name: str = "o"
    lines: list["Line"] = field(default_factory=list)
    note: "Note | None" = None


class Line(Entity, part_of=Order):
    name: str = "l"
    parts: list["Part"] = field(default_factory=list)
    label: "Label | None" = None


class Part(Entity, part_of=Line):
    name: str = "p"
    marks: list["Mark"] = field(default_factory=list)


class Mark(Entity, part_of=Part):
    name: str = "m"


class Label(Entity, part_of=Line):
    text: str = "lbl"


class Note(Entity, part_of=Order):
    text: str = "n"
    tags: list["Tag"] = field(default_factory=list)
    stamp: "Stamp | None" = None


class Stamp(Entity, part_of=Note):
    code: str = "s"


class Tag(Entity, part_of=Note):
    name: str = "t"


class Shelf(Aggregate):
    name: str = "s"
    racks: list["Rack"] = field(default_factory=list)


class Rack(Entity, part_of=Shelf):
    name: str = "r"
    bins: list["Bin"] = field(default_factory=list)


class Bin(Entity, part_of=Rack):
    name: str = "b"
    bags: list["Bag"] = field(default_factory=list)


class Bag(Entity, part_of=Bin):
    name: str = "c"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Line)
    test_domain.register(Part)
    test_domain.register(Mark)
    test_domain.register(Label)
    test_domain.register(Note)
    test_domain.register(Tag)
    test_domain.register(Stamp)
    test_domain.register(Shelf)
    test_domain.register(Rack)
    test_domain.register(Bin)
    test_domain.register(Bag)
    test_domain.init(traverse=False)


def _stored(cls):
    return current_domain.repository_for(cls)._dao.query.all().items


def _stored_ids(cls):
    return {item.id for item in _stored(cls)}


def _save(order):
    current_domain.repository_for(Order).add(order)


def _reload(order):
    return current_domain.repository_for(Order).get(order.id)


def _order_with_deep_line():
    part = Part(marks=[Mark()])
    line = Line(parts=[part], label=Label())
    order = Order(lines=[line], note=Note(tags=[Tag()], stamp=Stamp()))
    _save(order)
    assert len(_stored(Stamp)) == 1
    assert len(_stored(Mark)) == 1
    assert len(_stored(Label)) == 1
    assert len(_stored(Tag)) == 1
    return order


class TestRemoveHasManyChild:
    def test_remove_deletes_descendants_at_every_depth(self):
        order = _reload(_order_with_deep_line())

        order.lines.remove(order.lines[0])
        _save(order)

        assert _stored(Line) == []
        assert _stored(Part) == []
        assert _stored(Mark) == []

    def test_remove_deletes_has_one_grandchild(self):
        order = _reload(_order_with_deep_line())

        order.lines.remove(order.lines[0])
        _save(order)

        assert _stored(Label) == []

    def test_sibling_and_its_descendants_remain(self):
        kept_part = Part()
        kept = Line(parts=[kept_part])
        dropped = Line(parts=[Part()])
        order = Order(lines=[kept, dropped])
        _save(order)
        order = _reload(order)

        order.lines.remove(next(ln for ln in order.lines if ln.id == dropped.id))
        _save(order)

        assert _stored_ids(Line) == {kept.id}
        assert _stored_ids(Part) == {kept_part.id}

    def test_empty_list_deletes_every_child_and_its_descendants(self):
        order = _reload(_order_with_deep_line())

        order.lines = []
        _save(order)

        assert _stored(Line) == []
        assert _stored(Part) == []
        assert _stored(Mark) == []

    def test_flat_child_removal_deletes_only_that_row(self):
        kept = Mark()
        dropped = Mark()
        order = Order(lines=[Line(parts=[Part(marks=[kept, dropped])])])
        _save(order)
        order = _reload(order)

        part = order.lines[0].parts[0]
        part.marks.remove(next(m for m in part.marks if m.id == dropped.id))
        _save(order)

        assert _stored_ids(Mark) == {kept.id}
        assert len(_stored(Part)) == 1

    def test_child_added_and_removed_before_a_save_leaves_nothing(self):
        order = Order()
        _save(order)
        order = _reload(order)

        line = Line(parts=[Part()])
        order.lines.append(line)
        order.lines.remove(line)
        _save(order)

        assert _stored(Line) == []
        assert _stored(Part) == []

    def test_part_moved_to_a_kept_line_keeps_its_marks(self):
        mark = Mark()
        part = Part(marks=[mark])
        dropped = Line(parts=[part])
        kept = Line()
        order = Order(lines=[dropped, kept])
        _save(order)
        order = _reload(order)

        dropped = next(ln for ln in order.lines if ln.id == dropped.id)
        kept = next(ln for ln in order.lines if ln.id == kept.id)
        moved = dropped.parts[0]
        dropped.parts.remove(moved)
        kept.parts.append(moved)
        order.lines.remove(dropped)
        _save(order)

        assert _stored_ids(Line) == {kept.id}
        assert _stored_ids(Part) == {part.id}
        assert _stored_ids(Mark) == {mark.id}

    def test_part_moved_to_a_kept_line_can_be_edited_and_removed(self):
        part = Part()
        dropped = Line(parts=[part])
        kept = Line()
        order = Order(lines=[dropped, kept])
        _save(order)
        order = _reload(order)

        dropped = next(ln for ln in order.lines if ln.id == dropped.id)
        kept = next(ln for ln in order.lines if ln.id == kept.id)
        moved = dropped.parts[0]
        dropped.parts.remove(moved)
        kept.parts.append(moved)
        order.lines.remove(dropped)
        _save(order)

        moved.name = "edited"
        _save(order)
        assert [p.name for p in _stored(Part)] == ["edited"]

        kept.parts.remove(moved)
        _save(order)
        assert _stored(Part) == []

    def test_two_loaded_copies_of_one_row_are_deleted_once(self):
        part = Part()
        first = Line(parts=[part])
        second = Line()
        order = Order(lines=[first, second])
        _save(order)
        order = _reload(order)
        copy = _reload(order).lines[0].parts[0]
        assert copy.id == part.id

        first = next(ln for ln in order.lines if ln.id == first.id)
        second = next(ln for ln in order.lines if ln.id == second.id)
        first.parts.remove(first.parts[0])
        second.parts.append(copy)
        order.lines.remove(first)
        order.lines.remove(second)
        _save(order)

        assert _stored(Line) == []
        assert _stored(Part) == []

    def test_second_save_after_removal_deletes_nothing_more(self):
        order = _reload(_order_with_deep_line())
        order.lines.remove(order.lines[0])
        _save(order)

        _save(order)

        assert _stored(Line) == []
        assert len(_stored(Note)) == 1
        assert len(_stored(Tag)) == 1


class TestReplaceOrUnsetHasOneChild:
    def test_unset_deletes_descendants(self):
        order = _reload(_order_with_deep_line())

        order.note = None
        _save(order)

        assert _stored(Note) == []
        assert _stored(Tag) == []
        assert _stored(Stamp) == []

    def test_replace_deletes_old_child_descendants(self):
        order = _reload(_order_with_deep_line())

        new_note = Note(text="other")
        order.note = new_note
        _save(order)

        assert _stored_ids(Note) == {new_note.id}
        assert _stored(Tag) == []
        assert _stored(Stamp) == []

    def test_unsaved_grandchild_of_a_replaced_child_raises_nothing(self):
        order = _reload(_order_with_deep_line())

        order.note.tags.append(Tag(name="unsaved"))
        order.note = Note(text="other")
        _save(order)

        assert _stored(Tag) == []

    def test_replace_deletes_descendants_never_loaded(self):
        order = _reload(_order_with_deep_line())
        old_note = order.note

        order.note = Note(text="other")
        # The assignment's invariant check loads the old note's tags. Dropping
        # them afterwards leaves the save to fetch them from the store.
        Note.__container_fields__["tags"].delete_cached_value(old_note)
        del old_note.__dict__["tags"]
        _save(order)

        assert _stored(Tag) == []


@pytest.fixture
def dao_calls(monkeypatch):
    """Record each ``DAO.flush`` and ``DAO.delete`` call in order."""
    calls = []
    original_flush = DAO.flush
    original_delete = DAO.delete

    def flush(self):
        calls.append("flush")
        return original_flush(self)

    def delete(self, entity_obj):
        calls.append(type(entity_obj).__name__)
        return original_delete(self, entity_obj)

    monkeypatch.setattr(DAO, "flush", flush)
    monkeypatch.setattr(DAO, "delete", delete)
    return calls


def test_a_flush_separates_each_descendant_delete_from_its_parents(dao_calls):
    shelf = Shelf(racks=[Rack(bins=[Bin(bags=[Bag()])])])
    current_domain.repository_for(Shelf).add(shelf)
    shelf = current_domain.repository_for(Shelf).get(shelf.id)
    shelf.racks.remove(shelf.racks[0])
    dao_calls.clear()

    current_domain.repository_for(Shelf).add(shelf)

    deletes = dao_calls[dao_calls.index("Bag") :]
    assert deletes[:5] == ["Bag", "flush", "Bin", "flush", "Rack"]


_DELETE_FROM = re.compile(r"DELETE\s+FROM\s+([^\s(]+)", re.IGNORECASE)


def _deleted_tables(captured):
    tables = []
    for statement, _params in captured:
        match = _DELETE_FROM.search(statement)
        if match:
            name = match.group(1).rsplit(".", 1)[-1]
            tables.append(name.strip('"`[]').lower())
    return tables


@pytest.mark.database
@pytest.mark.basic_storage
@pytest.mark.usefixtures("db")
class TestRemoveOnDatabase:
    def test_remove_deletes_descendants(self):
        order = _reload(_order_with_deep_line())

        order.lines.remove(order.lines[0])
        _save(order)

        assert _stored(Line) == []
        assert _stored(Part) == []
        assert _stored(Mark) == []
        assert _stored(Label) == []

    def test_unset_has_one_deletes_descendants(self):
        order = _reload(_order_with_deep_line())

        order.note = None
        _save(order)

        assert _stored(Note) == []
        assert _stored(Tag) == []

    def test_replace_has_one_deletes_old_descendants(self):
        order = _reload(_order_with_deep_line())

        new_note = Note(text="other")
        order.note = new_note
        _save(order)

        assert _stored_ids(Note) == {new_note.id}
        assert _stored(Tag) == []
        assert _stored(Stamp) == []

    def test_unsaved_grandchild_of_a_replaced_child_raises_nothing(self):
        order = _reload(_order_with_deep_line())

        order.note.tags.append(Tag(name="unsaved"))
        order.note = Note(text="other")
        _save(order)

        assert _stored(Tag) == []

    def test_descendant_rows_deleted_before_their_parent(self):
        """On the in-memory backend nothing is captured, so the order check is skipped."""
        shelf = Shelf(racks=[Rack(bins=[Bin(bags=[Bag()])])])
        current_domain.repository_for(Shelf).add(shelf)
        shelf = current_domain.repository_for(Shelf).get(shelf.id)

        shelf.racks.remove(shelf.racks[0])
        with capture_queries() as captured, UnitOfWork():
            current_domain.repository_for(Shelf).add(shelf)

        assert _stored(Bag) == []
        tables = _deleted_tables(captured)
        if not tables:
            engine = getattr(
                provider_adapter(current_domain, "default"), "_engine", None
            )
            assert engine is None, "no DELETEs captured on a SQL backend"
            return
        assert tables.index("bag") < tables.index("bin") < tables.index("rack")
