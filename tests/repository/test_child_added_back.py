"""A stored child removed from a ``HasMany`` and added back keeps its enclosed entities (#2971)."""

import pytest

from protean import Aggregate, Entity, UnitOfWork
from protean.fields import HasMany, String
from protean.utils.globals import current_domain

_MODULE = "tests.repository.test_child_added_back"


class Order(Aggregate):
    name: String(default="o")
    lines = HasMany(f"{_MODULE}.Line")


class Line(Entity, part_of=Order):
    name: String(default="l")
    parts = HasMany(f"{_MODULE}.Part")


class Part(Entity, part_of=Line):
    name: String(default="p")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Line)
    test_domain.register(Part)
    test_domain.init(traverse=False)


def _stored_names(cls):
    items = current_domain.repository_for(cls)._dao.query.all().items
    return sorted(item.name for item in items)


def _add(order):
    current_domain.repository_for(Order).add(order)


def _load(order):
    return current_domain.repository_for(Order).get(order.id)


def _line(order, name):
    [line] = [line for line in order.lines if line.name == name]
    return line


def _parts_by_line(order):
    """Return the part names of each line of ``order``, as storage holds them."""
    return {
        line.name: sorted(part.name for part in line.parts)
        for line in _load(order).lines
    }


def _assert_stored(order, expected):
    """Check the rows and the reloaded order against the part names of each line."""
    assert _stored_names(Line) == sorted(expected)
    assert _stored_names(Part) == sorted(
        part for parts in expected.values() for part in parts
    )
    assert _parts_by_line(order) == expected


@pytest.fixture
def order():
    """Store an order and load it with lines ``a`` (holding part ``x``) and ``b``."""
    order = Order(lines=[Line(name="a", parts=[Part(name="x")]), Line(name="b")])
    _add(order)
    return _load(order)


def _remove_then(order, change):
    """Remove line ``a`` and call ``change`` with it."""
    line = _line(order, "a")
    order.remove_lines(line)
    change(line)


def _roll_back_removal_then(order, change):
    """Save the removal of line ``a``, call ``change`` with it, and roll back."""
    line = _line(order, "a")
    with pytest.raises(RuntimeError, match="roll back"):
        with UnitOfWork():
            order.remove_lines(line)
            _add(order)
            change(line)
            raise RuntimeError("roll back")


both_sequences = pytest.mark.parametrize(
    "sequence", [_remove_then, _roll_back_removal_then]
)


def _assert_nothing_tracked(order):
    tracker = order._temp_cache["lines"]
    assert tracker.added == {}
    assert tracker.removed == {}


@both_sequences
def test_a_child_added_back_keeps_its_enclosed_entities(order, sequence):
    sequence(order, order.add_lines)

    _assert_nothing_tracked(order)
    _add(order)
    _assert_stored(order, {"a": ["x"], "b": []})


@pytest.mark.database
@pytest.mark.transactional
@both_sequences
def test_a_child_added_back_keeps_its_enclosed_entities_on_database(order, sequence):
    sequence(order, order.add_lines)

    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})


@both_sequences
def test_a_loaded_copy_added_back_keeps_the_enclosed_entities(order, sequence):
    copy = _line(_load(order), "a")

    sequence(order, lambda line: order.add_lines(copy))

    _assert_nothing_tracked(order)
    _add(order)
    _assert_stored(order, {"a": ["x"], "b": []})


@both_sequences
def test_an_edit_before_the_child_is_added_back_is_stored(order, sequence):
    def rename_and_add_back(line):
        line.name = "a2"
        order.add_lines(line)

    sequence(order, rename_and_add_back)
    _add(order)

    _assert_stored(order, {"a2": ["x"], "b": []})


@both_sequences
def test_a_new_object_with_the_same_identity_replaces_the_child(order, sequence):
    sequence(order, lambda line: order.add_lines(Line(id=line.id, name="a2")))
    _add(order)

    _assert_stored(order, {"a2": [], "b": []})


@both_sequences
def test_a_child_added_back_and_removed_again_is_deleted(order, sequence):
    def add_back_and_remove(line):
        order.add_lines(line)
        order.remove_lines(line)

    sequence(order, add_back_and_remove)
    _add(order)

    _assert_stored(order, {"b": []})


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        (lambda line: [line, line], {"a": ["x"], "b": []}),
        (
            lambda line: [Line(id=line.id, name="a2"), line],
            {"a": ["x"], "b": []},
        ),
        (
            lambda line: [line, Line(id=line.id, name="a2")],
            {"a2": [], "b": []},
        ),
    ],
    ids=["same-object-twice", "stored-object-last", "new-object-last"],
)
def test_the_last_object_given_for_an_identity_decides(order, items, expected):
    _remove_then(order, lambda line: order.add_lines(items(line)))
    _add(order)

    _assert_stored(order, expected)


@pytest.mark.parametrize(
    ("items", "expected"),
    [
        (
            lambda new, line: [new, line],
            {"a": ["x"], "b": []},
        ),
        (
            lambda new, line: [line, new],
            {"a2": ["y"], "b": []},
        ),
    ],
    ids=["stored-object-last", "new-object-last"],
)
def test_the_enclosed_entities_of_an_earlier_duplicate_are_not_stored(
    order, items, expected
):
    def add_both(line):
        new = Line(id=line.id, name="a2", parts=[Part(name="y")])
        order.add_lines(items(new, line))

    _remove_then(order, add_both)

    assert sorted(line.name for line in order.lines) == sorted(expected)
    _add(order)
    _assert_stored(order, expected)


def test_a_new_child_given_twice_in_one_call_is_held_once(order):
    new = Line(name="c", parts=[Part(name="z")])

    order.add_lines([new, new])

    assert sorted(line.name for line in order.lines) == ["a", "b", "c"]
    _add(order)
    _assert_stored(order, {"a": ["x"], "b": [], "c": ["z"]})


def test_a_retry_after_a_second_save_keeps_the_enclosed_entities(order):
    def add_back_and_save(line):
        order.add_lines(line)
        _add(order)

    _roll_back_removal_then(order, add_back_and_save)
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})


def test_a_part_added_after_the_saved_removal_is_stored_on_retry(order):
    def add_part_and_add_back(line):
        line.add_parts(Part(name="y"))
        order.add_lines(line)

    _roll_back_removal_then(order, add_part_and_add_back)
    _add(order)

    _assert_stored(order, {"a": ["x", "y"], "b": []})


def test_the_field_reads_the_child_added_back_from_storage(order):
    _remove_then(order, order.add_lines)

    Order.__dict__["lines"].delete_cached_value(order)

    assert sorted(line.name for line in order.lines) == ["a", "b"]


def _replace_and_save(order, line):
    replacement = Line(id=line.id, name="a2")
    order.add_lines(replacement)
    _add(order)
    order.remove_lines(replacement)


def test_the_first_object_added_back_after_a_saved_replacement_is_stored(order):
    line = _line(order, "a")
    order.remove_lines(line)
    _add(order)
    _replace_and_save(order, line)

    order.add_lines(line)
    _add(order)

    assert _stored_names(Line) == ["a", "b"]


def test_a_retry_deletes_the_child_when_its_saved_replacement_is_removed(order):
    _roll_back_removal_then(order, lambda line: _replace_and_save(order, line))
    _add(order)

    _assert_stored(order, {"b": []})


def test_a_retry_keeps_the_child_added_back_after_a_saved_replacement(order):
    def replace_then_add_back(line):
        _replace_and_save(order, line)
        order.add_lines(line)

    _roll_back_removal_then(order, replace_then_add_back)
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})
