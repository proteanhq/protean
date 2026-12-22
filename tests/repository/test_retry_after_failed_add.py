"""A retry of ``add()`` after it failed part-way writes every change again (#2595)."""

import pytest

from protean import Aggregate, Entity
from protean.core import repository
from protean.fields import HasMany, HasOne, String
from protean.infra.dao import DAO
from protean.utils.globals import current_domain

_MODULE = "tests.repository.test_retry_after_failed_add"


class Order(Aggregate):
    name: String(default="o")
    lines = HasMany(f"{_MODULE}.Line")
    note = HasOne(f"{_MODULE}.Note")


class Line(Entity, part_of=Order):
    name: String(default="l")
    parts = HasMany(f"{_MODULE}.Part")


class Part(Entity, part_of=Line):
    name: String(default="p")


class Note(Entity, part_of=Order):
    text: String(default="n")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Line)
    test_domain.register(Part)
    test_domain.register(Note)
    test_domain.init(traverse=False)


def _stored(cls):
    return current_domain.repository_for(cls)._dao.query.all().items


def _stored_names(cls):
    return {item.name for item in _stored(cls)}


def _add(order):
    current_domain.repository_for(Order).add(order)


def _stored_order():
    """Store an order with lines ``a`` (holding part ``x``) and ``b`` and note ``n1``, and load it."""
    order = Order(
        lines=[Line(name="a", parts=[Part(name="x")]), Line(name="b")],
        note=Note(text="n1"),
    )
    _add(order)
    return current_domain.repository_for(Order).get(order.id)


def _line(order, name):
    [line] = [line for line in order.lines if line.name == name]
    return line


@pytest.fixture
def fail_on_new_line(monkeypatch):
    """Return a function that makes ``DAO.save`` raise once, on the first new ``Line``.

    The function returns the list that records the failure.
    """
    original_save = DAO.save
    failed = []

    def save(self, entity_obj, *args, **kwargs):
        if not failed and isinstance(entity_obj, Line) and entity_obj.state_.is_new:
            failed.append(entity_obj)
            raise RuntimeError("save failed")
        return original_save(self, entity_obj, *args, **kwargs)

    def arm():
        monkeypatch.setattr(DAO, "save", save)
        return failed

    return arm


@pytest.fixture
def fail_after_root_caches_clear(monkeypatch):
    """Return a function that makes the clear of the order's change records raise once it has cleared them.

    The function returns the list that records the failure.
    """
    original_clear = repository._clear_caches
    failed = []

    def clear(*args):
        original_clear(*args)
        cache_clears = args[-1]
        if not failed and any(isinstance(ent, Order) for ent, _ in cache_clears):
            failed.append(True)
            raise RuntimeError("fault after clear")

    def arm():
        monkeypatch.setattr(repository, "_clear_caches", clear)
        return failed

    return arm


def _retry_after_failed_new_line():
    order = _stored_order()
    order.remove_lines(_line(order, "a"))
    order.add_lines(Line(name="new"))
    return order


def test_retry_after_a_failed_child_save_deletes_and_adds(fail_on_new_line):
    order = _retry_after_failed_new_line()
    failed = fail_on_new_line()

    with pytest.raises(RuntimeError, match="save failed"):
        _add(order)
    assert [line.name for line in failed] == ["new"]

    _add(order)

    assert _stored_names(Line) == {"b", "new"}
    assert _stored(Part) == []


def _remove_line_a(order):
    order.remove_lines(_line(order, "a"))


def _unset_note(order):
    order.note = None


def _replace_note(order):
    order.note = Note(text="n2")


def _remove_part_x(order):
    line_a = _line(order, "a")
    line_a.remove_parts(line_a.parts[0])


def _assert_line_a_removed():
    assert _stored_names(Line) == {"b"}
    assert _stored(Part) == []


def _assert_note_removed():
    assert _stored(Note) == []


def _assert_note_replaced():
    assert {note.text for note in _stored(Note)} == {"n2"}


def _assert_part_x_removed():
    assert _stored(Part) == []
    assert _stored_names(Line) == {"a", "b"}


@pytest.mark.parametrize(
    ("change", "check"),
    [
        (_remove_line_a, _assert_line_a_removed),
        (_unset_note, _assert_note_removed),
        (_replace_note, _assert_note_replaced),
        (_remove_part_x, _assert_part_x_removed),
    ],
)
def test_retry_after_a_fault_past_the_clear_writes_the_change(
    fail_after_root_caches_clear, change, check
):
    order = _stored_order()
    change(order)
    failed = fail_after_root_caches_clear()

    with pytest.raises(RuntimeError, match="fault after clear"):
        _add(order)
    assert failed == [True]

    _add(order)

    check()


@pytest.mark.database
@pytest.mark.transactional
def test_retry_after_a_failed_child_save_on_database(fail_on_new_line):
    order = _retry_after_failed_new_line()
    failed = fail_on_new_line()

    with pytest.raises(RuntimeError, match="save failed"):
        _add(order)
    assert [line.name for line in failed] == ["new"]

    _add(order)

    assert _stored_names(Line) == {"b", "new"}
    assert _stored(Part) == []
