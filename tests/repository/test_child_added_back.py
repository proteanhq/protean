"""A stored child removed from a child list and added back keeps its enclosed entities (#2971).

A new object with the identity of the removed child replaces it.
"""

import pytest

from protean import Aggregate, Entity, Repository, UnitOfWork, invariant
from protean.exceptions import IncorrectUsageError, ValidationError
from protean.fields import field
from protean.utils.globals import current_domain

_MODULE = "tests.repository.test_child_added_back"


class Order(Aggregate):
    name: str = "o"
    lines: list["Line"] = field(default_factory=list)


class Line(Entity, part_of=Order):
    name: str = "l"
    parts: list["Part"] = field(default_factory=list)
    cover: "Cover | None" = None


class Part(Entity, part_of=Line):
    name: str = "p"
    stamps: list["Stamp"] = field(default_factory=list)


class Stamp(Entity, part_of=Part):
    name: str = "s"


class Cover(Entity, part_of=Line):
    name: str = "c"


class Crate(Aggregate, fact_events=True):
    needs_mark: bool = False
    needs_note: bool = False
    boxes: list["Box"] = field(default_factory=list)

    @invariant.post
    def each_box_must_have_a_mark(self):
        if self.needs_mark and not all(box.marks for box in self.boxes):
            raise ValidationError({"boxes": ["needs a mark"]})

    @invariant.post
    def each_mark_must_have_a_note(self):
        if self.needs_note and not all(
            mark.notes for box in self.boxes for mark in box.marks
        ):
            raise ValidationError({"boxes": ["needs a note"]})


class Box(Entity, part_of=Crate):
    text: str = "b"
    marks: list["Mark"] = field(default_factory=list)


class Mark(Entity, part_of=Box):
    name: str = "m"
    notes: list["Note"] = field(default_factory=list)


class Note(Entity, part_of=Mark):
    name: str = "n"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Order)
    test_domain.register(Line)
    test_domain.register(Part)
    test_domain.register(Cover)
    test_domain.register(Stamp)
    test_domain.register(Crate)
    test_domain.register(Box)
    test_domain.register(Mark)
    test_domain.register(Note)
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


def _load_line(order, name):
    """Load line ``name`` with the entities under it through its own DAO, so no aggregate holds it."""
    line = current_domain.repository_for(Line)._dao.get(_line(order, name).id)
    # Reading a field loads it now, before the test changes the rows.
    assert all(part.stamps is not None for part in line.parts)
    assert line.cover is None or line.cover.name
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
    order.lines.remove(line)
    change(line)


def _roll_back_removal_then(order, change):
    """Save the removal of line ``a``, call ``change`` with it, and roll back."""
    line = _line(order, "a")
    with pytest.raises(RuntimeError, match="roll back"):
        with UnitOfWork():
            order.lines.remove(line)
            _add(order)
            change(line)
            raise RuntimeError("roll back")


both_sequences = pytest.mark.parametrize(
    "sequence", [_remove_then, _roll_back_removal_then]
)


def _assert_no_pending_add_or_remove(order):
    tracker = order._temp_cache["lines"]
    assert tracker.added == {}
    assert tracker.removed == {}


@both_sequences
def test_a_child_added_back_keeps_its_enclosed_entities(order, sequence):
    sequence(order, order.lines.append)

    _assert_no_pending_add_or_remove(order)
    _add(order)
    _assert_stored(order, {"a": ["x"], "b": []})


@pytest.mark.database
@pytest.mark.transactional
@pytest.mark.usefixtures("db")
@both_sequences
def test_a_child_added_back_keeps_its_enclosed_entities_on_database(order, sequence):
    sequence(order, order.lines.append)

    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})


@both_sequences
def test_a_loaded_copy_added_back_keeps_the_enclosed_entities(order, sequence):
    copy = _load_line(order, "a")

    sequence(order, lambda line: order.lines.append(copy))

    _assert_no_pending_add_or_remove(order)
    _add(order)
    _assert_stored(order, {"a": ["x"], "b": []})


@both_sequences
def test_an_edit_before_the_child_is_added_back_is_stored(order, sequence):
    def rename_and_add_back(line):
        line.name = "a2"
        order.lines.append(line)

    sequence(order, rename_and_add_back)
    _add(order)

    _assert_stored(order, {"a2": ["x"], "b": []})


@both_sequences
def test_a_new_object_with_the_same_identity_replaces_the_child(order, sequence):
    sequence(order, lambda line: order.lines.append(Line(id=line.id, name="a2")))
    _add(order)

    _assert_stored(order, {"a2": [], "b": []})


def _give_new_entities(line, part, cover):
    line.parts.clear()
    line.parts.append(Part(id=part.id, name="x2"))
    line.cover = Cover(id=cover.id, name="c2")


def _give_loaded_entities(line, part, cover):
    [loaded] = [loaded for loaded in line.parts if loaded.id == part.id]
    line.parts = [loaded]
    line.cover = line.cover


def _give_enclosed_entities(line, part, cover):
    line.parts.clear()
    line.parts.append(part)
    line.cover = cover


@pytest.mark.database
@pytest.mark.usefixtures("db")
@pytest.mark.parametrize(
    "give, part_name, cover_name, give_first",
    [
        (_give_new_entities, "x2", "c2", True),
        (_give_new_entities, "x2", "c2", False),
        (_give_loaded_entities, "x", "c", True),
        (_give_loaded_entities, "x", "c", False),
        # A new line takes the entities of a held one only after the order holds it.
        (_give_enclosed_entities, "x", "c", False),
    ],
)
def test_a_new_object_stores_only_the_entities_given_under_stored_identities(
    give, part_name, cover_name, give_first
):
    order = Order(
        lines=[
            Line(name="a", parts=[Part(name="x"), Part(name="y")], cover=Cover()),
        ]
    )
    _add(order)
    order = _load(order)
    line = _line(order, "a")
    [part] = [part for part in line.parts if part.name == "x"]
    cover = line.cover

    order.lines.remove(line)
    replacement = Line(id=line.id, name="a2")
    if give_first:
        give(replacement, part, cover)
        order.lines.append(replacement)
    else:
        order.lines.append(replacement)
        give(replacement, part, cover)
    _add(order)

    _assert_stored(order, {"a2": [part_name]})
    assert _stored_names(Cover) == [cover_name]
    assert _line(_load(order), "a2").cover.name == cover_name


def test_a_replacement_given_the_stored_part_keeps_that_part(order):
    line = _line(order, "a")

    order.lines.remove(line)
    # The order holds the part, so it takes the new line first.
    replacement = Line(id=line.id, name="a2")
    order.lines.append(replacement)
    with pytest.raises(IncorrectUsageError, match="already holds"):
        replacement.parts.append(line.parts[0])
    replacement.parts.clear()
    replacement.parts.extend(line.parts)
    _add(order)

    _assert_stored(order, {"a2": ["x"], "b": []})


@both_sequences
def test_a_child_added_back_and_removed_again_is_deleted(order, sequence):
    def add_back_and_remove(line):
        order.lines.append(line)
        order.lines.remove(line)

    sequence(order, add_back_and_remove)
    _add(order)

    _assert_stored(order, {"b": []})


def test_a_retry_after_a_second_save_keeps_the_enclosed_entities(order):
    def add_back_and_save(line):
        order.lines.append(line)
        _add(order)

    _roll_back_removal_then(order, add_back_and_save)
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})


def test_a_part_added_after_the_saved_removal_is_stored_on_retry(order):
    def add_part_and_add_back(line):
        line.parts.append(Part(name="y"))
        order.lines.append(line)

    _roll_back_removal_then(order, add_part_and_add_back)
    _add(order)

    _assert_stored(order, {"a": ["x", "y"], "b": []})


@both_sequences
def test_edits_survive_when_the_field_is_no_longer_loaded(order, sequence):
    def edit_add_back_and_unload(line):
        line.name = "a2"
        line.parts[0].name = "x2"
        order.lines.append(line)
        Order.__dict__["lines"].delete_cached_value(order)

    sequence(order, edit_add_back_and_unload)

    assert sorted(line.name for line in order.lines) == ["a2", "b"]
    _assert_no_pending_add_or_remove(order)
    _add(order)
    _assert_stored(order, {"a2": ["x2"], "b": []})


def test_a_child_added_back_is_written_once(order, monkeypatch):
    written = []
    persist_child = Repository._persist_child

    def record(repo, child_cls, item):
        written.append(item)
        persist_child(repo, child_cls, item)

    monkeypatch.setattr(Repository, "_persist_child", record)
    line = _line(order, "a")
    _remove_then(order, order.lines.append)
    _add(order)

    assert [id(item) for item in written] == [id(line)]


def _rename_enclosed(line):
    line.parts[0].name = "x2"
    line.parts[0].stamps[0].name = "s2"
    line.cover.name = "k2"


@pytest.mark.parametrize("save_again", [False, True])
def test_a_retry_stores_the_edits_of_enclosed_entities(order, save_again):
    line = _line(order, "a")
    line.cover = Cover(name="k")
    line.parts[0].stamps.append(Stamp(name="s"))
    _add(order)
    order = _load(order)

    def edit_and_add_back(line):
        _rename_enclosed(line)
        order.lines.append(line)
        if save_again:
            _add(order)

    _roll_back_removal_then(order, edit_and_add_back)
    _add(order)

    _assert_stored(order, {"a": ["x2"], "b": []})
    assert _stored_names(Stamp) == ["s2"]
    assert _stored_names(Cover) == ["k2"]


def test_edits_before_a_rollback_are_stored_when_the_child_is_added_back_after_it(
    order,
):
    line = _line(order, "a")

    def edit(line):
        line.name = "a2"
        line.parts[0].name = "x2"

    _roll_back_removal_then(order, edit)
    order.lines.append(line)
    _add(order)

    _assert_stored(order, {"a2": ["x2"], "b": []})


def _replace_and_save(order, line):
    replacement = Line(id=line.id, name="a2")
    order.lines.append(replacement)
    _add(order)
    order.lines.remove(replacement)


def test_the_first_object_added_back_after_a_saved_replacement_is_stored(order):
    line = _line(order, "a")
    order.lines.remove(line)
    _add(order)
    _replace_and_save(order, line)

    order.lines.append(line)
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})


def test_a_retry_deletes_the_child_when_its_saved_replacement_is_removed(order):
    _roll_back_removal_then(order, lambda line: _replace_and_save(order, line))
    _add(order)

    _assert_stored(order, {"b": []})


def test_a_retry_keeps_the_child_added_back_after_a_saved_replacement(order):
    def replace_then_add_back(line):
        _replace_and_save(order, line)
        order.lines.append(line)

    _roll_back_removal_then(order, replace_then_add_back)
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})


def test_a_part_moved_to_another_line_and_back_stays_stored(order):
    a, b = _line(order, "a"), _line(order, "b")
    [x] = a.parts

    a.parts.remove(x)
    b.parts.append(x)
    b.parts.remove(x)
    a.parts.append(x)
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})


def test_a_part_moved_back_after_a_saved_move_stays_stored_on_retry(order):
    a, b = _line(order, "a"), _line(order, "b")
    [x] = a.parts

    with pytest.raises(RuntimeError, match="roll back"):
        with UnitOfWork():
            a.parts.remove(x)
            b.parts.append(x)
            _add(order)
            b.parts.remove(x)
            a.parts.append(x)
            raise RuntimeError("roll back")
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})


@pytest.mark.parametrize("roll_back", [False, True])
def test_a_loaded_copy_added_after_a_second_removal_is_stored(order, roll_back):
    copy = _load_line(order, "a")

    def add_remove_and_add_copy(line):
        order.lines.append(line)
        order.lines.remove(line)
        order.lines.append(copy)

    if roll_back:
        _roll_back_removal_then(order, add_remove_and_add_copy)
    else:
        line = _line(order, "a")
        order.lines.remove(line)
        _add(order)
        add_remove_and_add_copy(line)
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})


@pytest.mark.parametrize("copied", [False, True], ids=["same-object", "loaded-copy"])
def test_a_child_added_back_after_a_failed_save_is_stored_on_retry(order, copied):
    line = _line(order, "a")
    added_back = _load_line(order, "a") if copied else line
    other = Order(name="other", lines=[Line(name="taken")])
    _add(other)
    stored, clash = Line(name="new"), Line(id=other.lines[0].id)

    with pytest.raises(RuntimeError, match="roll back"):
        with UnitOfWork():
            order.lines.remove(line)
            order.lines.append(stored)
            order.lines.append(clash)
            with pytest.raises(ValidationError):
                _add(order)
            assert line.state_.is_destroyed
            order.lines.remove(stored)
            order.lines.remove(clash)
            order.lines.append(added_back)
            raise RuntimeError("roll back")

    _assert_no_pending_add_or_remove(order)
    _add(order)
    assert _parts_by_line(order) == {"a": ["x"], "b": []}
    assert _stored_names(Line) == ["a", "b", "taken"]


def test_a_retry_after_a_failed_replacement_deletes_the_removed_child(order):
    other = Order(name="other", lines=[Line(name="taken")])
    _add(other)
    line = _line(order, "a")
    replacement, clash = Line(id=line.id, name="a2"), Line(id=other.lines[0].id)

    with pytest.raises(RuntimeError, match="roll back"):
        with UnitOfWork():
            order.lines.remove(line)
            order.lines.append(replacement)
            order.lines.append(clash)
            with pytest.raises(ValidationError):
                _add(order)
            order.lines.remove(replacement)
            order.lines.remove(clash)
            raise RuntimeError("roll back")
    _add(order)

    assert _stored_names(Line) == ["b", "taken"]
    assert _stored_names(Part) == []


@pytest.mark.parametrize("roll_back", [False, True])
def test_a_part_moved_off_a_line_that_is_stored_again_keeps_its_row(order, roll_back):
    a, b = _line(order, "a"), _line(order, "b")
    [x] = a.parts
    order.lines.remove(a)
    _add(order)

    def move_and_add_back():
        a.parts.remove(x)
        b.parts.append(x)
        order.lines.append(a)
        _add(order)

    if roll_back:
        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                move_and_add_back()
                raise RuntimeError("roll back")
        _add(order)
    else:
        move_and_add_back()

    _assert_stored(order, {"a": [], "b": ["x"]})


def test_a_child_added_back_replaces_a_saved_replacement_on_retry(order):
    line = _line(order, "a")
    replacement = Line(id=line.id, name="a2", parts=[Part(name="y")])
    order.lines.remove(line)
    _add(order)
    order.lines.append(replacement)
    _add(order)
    order.lines.remove(replacement)

    with pytest.raises(RuntimeError, match="roll back"):
        with UnitOfWork():
            _add(order)
            order.lines.append(line)
            raise RuntimeError("roll back")
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})
    assert _stored_names(Part) == ["x"]


def test_a_copy_loaded_before_a_replacement_replaces_it(order):
    copy = _load_line(order, "a")
    assert [part.name for part in copy.parts] == ["x"]
    line = _line(order, "a")
    replacement = Line(id=line.id, name="a2", parts=[Part(name="y")])
    order.lines.remove(line)
    _add(order)
    order.lines.append(replacement)
    _add(order)

    order.lines.remove(replacement)
    order.lines.append(copy)
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})
    assert _stored_names(Part) == ["x"]


def test_a_retry_stores_the_copy_that_took_the_place_of_a_saved_replacement(order):
    copy = _load_line(order, "a")

    def replace_then_add_copy(line):
        _replace_and_save(order, line)
        order.lines.append(copy)

    _roll_back_removal_then(order, replace_then_add_copy)
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})


@pytest.mark.parametrize("copied", [False, True], ids=["same-object", "loaded-copy"])
def test_a_child_added_back_after_a_committed_removal_is_stored_again(order, copied):
    line = _line(order, "a")
    line.cover = Cover(name="k")
    _add(order)
    added_back = _load_line(order, "a") if copied else line
    assert [part.name for part in added_back.parts] == ["x"]
    assert added_back.cover.name == "k"

    order.lines.remove(line)
    _add(order)
    assert _stored_names(Part) == []
    assert _stored_names(Cover) == []
    order.lines.append(added_back)
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})
    assert _line(_load(order), "a").cover.name == "k"


def test_a_child_removed_by_another_object_with_its_identity_is_kept(order):
    line = _line(order, "a")

    order.lines.remove(Line(id=line.id))
    order.lines.append(line)

    _assert_no_pending_add_or_remove(order)
    _add(order)
    _assert_stored(order, {"a": ["x"], "b": []})


def test_a_copy_replaces_a_line_that_differs_in_a_nested_entity(order):
    copy = _load_line(order, "a")
    [x] = copy.parts
    assert x.stamps == []
    line = _line(order, "a")
    replacement = Part(id=x.id, name="x2", stamps=[Stamp(name="s")])
    order.lines.remove(line)
    _add(order)
    order.lines.append(Line(id=line.id, name="a2", parts=[replacement]))
    _add(order)
    order = _load(order)

    order.lines.remove(_line(order, "a2"))
    order.lines.append(copy)
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})
    assert _stored_names(Stamp) == []


def test_a_retry_keeps_the_child_when_the_field_is_no_longer_loaded(order):
    def add_back_and_unload(line):
        order.lines.append(line)
        Order.__dict__["lines"].delete_cached_value(order)

    _roll_back_removal_then(order, add_back_and_unload)

    _assert_no_pending_add_or_remove(order)
    _add(order)
    _assert_stored(order, {"a": ["x"], "b": []})


def test_the_cover_of_a_deleted_line_is_stored_on_another_line(order):
    a, b = _line(order, "a"), _line(order, "b")
    cover = Cover(name="k")
    a.cover = cover
    _add(order)
    order.lines.remove(a)
    _add(order)

    b.cover = cover
    _add(order)

    assert _line(_load(order), "b").cover.name == "k"


def test_a_line_stored_again_leaves_the_part_it_gave_away_to_its_new_line(order):
    a, b = _line(order, "a"), _line(order, "b")
    [x] = a.parts
    a.parts.remove(x)
    b.parts.append(x)
    order.lines.remove(a)
    _add(order)
    assert _stored_names(Part) == ["x"]

    order.lines.append(a)
    b.parts.remove(x)
    _add(order)

    _assert_stored(order, {"a": [], "b": []})


@pytest.mark.parametrize("roll_back", [False, True])
def test_a_line_stored_again_keeps_the_cover_it_gave_away(order, roll_back):
    a, b = _line(order, "a"), _line(order, "b")
    a.cover = cover = Cover(name="k")
    _add(order)
    a.cover = None
    b.cover = cover
    order.lines.remove(a)
    _add(order)
    assert _stored_names(Cover) == ["k"]

    order.lines.append(a)
    a.cover = Cover(name="k2")
    if roll_back:
        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                _add(order)
                raise RuntimeError("roll back")
    _add(order)

    loaded = _load(order)
    assert _line(loaded, "a").cover.name == "k2"
    assert _line(loaded, "b").cover.name == "k"


def test_a_copy_loaded_before_a_part_was_stored_replaces_the_child(order):
    copy = _load_line(order, "a")
    assert [part.name for part in copy.parts] == ["x"]
    line = _line(order, "a")
    line.parts.append(Part(name="y"))
    _add(order)

    _remove_then(order, lambda _: order.lines.append(copy))
    _add(order)

    _assert_stored(order, {"a": ["x"], "b": []})


def _marks_by_box(crate):
    return {box.text: [mark.name for mark in box.marks] for box in crate.boxes}


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestReplacementInAListIsCheckedAndReportedAsStored:
    """A new object with a removed child's identity is saved without the entities it loaded (#3175)."""

    def _crate(self, *others, **values):
        """Store and load a crate that holds box ``b1`` with mark ``m1``, and ``others``."""
        repo = current_domain.repository_for(Crate)
        box = Box(text="b1", marks=[Mark(name="m1")])
        crate = Crate(boxes=[box, *others], **values)
        repo.add(crate)
        return repo, repo.get(crate.id)

    def _replace_box(self, crate, **values):
        """Put a new box ``b2`` with the identity of box ``b1`` in its place."""
        [box] = [box for box in crate.boxes if box.text == "b1"]
        crate.boxes.remove(box)
        replacement = Box(id=box.id, text="b2", **values)
        crate.boxes.append(replacement)
        return replacement

    def _assert_saved_without_marks(self, repo, crate):
        [event] = crate._events
        assert [(box.text, box.marks) for box in event.boxes] == [("b2", [])]
        assert _marks_by_box(crate) == {"b2": []}
        assert _stored_names(Mark) == []
        assert _marks_by_box(repo.get(crate.id)) == {"b2": []}

    def test_save_refuses_a_replacement_that_breaks_an_invariant_as_stored(self):
        repo, crate = self._crate(needs_mark=True)
        box = self._replace_box(crate)

        # A retry with no change is refused too.
        for _ in range(2):
            with pytest.raises(ValidationError) as error:
                repo.add(crate)
            assert error.value.messages == {"boxes": ["needs a mark"]}
            assert [mark.name for mark in box.marks] == ["m1"]
            assert _marks_by_box(repo.get(crate.id)) == {"b1": ["m1"]}

        box.marks.append(Mark(name="m2"))
        repo.add(crate)
        assert _marks_by_box(repo.get(crate.id)) == {"b2": ["m2"]}
        assert _stored_names(Mark) == ["m2"]

    def test_fact_event_lists_only_the_entities_that_the_save_stores(self):
        repo, crate = self._crate()
        self._replace_box(crate)
        assert _marks_by_box(crate) == {"b2": ["m1"]}

        with UnitOfWork():
            repo.add(crate)
            self._assert_saved_without_marks(repo, crate)

        assert _marks_by_box(repo.get(crate.id)) == {"b2": []}

    @pytest.mark.transactional
    @pytest.mark.parametrize("saves", [1, 2])
    def test_a_retry_after_a_rollback_equals_a_first_save(self, saves):
        repo, crate = self._crate()
        self._replace_box(crate)
        assert _marks_by_box(crate) == {"b2": ["m1"]}

        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                for _ in range(saves):
                    repo.add(crate)
                assert _marks_by_box(crate) == {"b2": []}
                raise RuntimeError("roll back")
        assert _marks_by_box(crate) == {"b2": ["m1"]}
        assert _marks_by_box(repo.get(crate.id)) == {"b1": ["m1"]}

        with UnitOfWork():
            repo.add(crate)
            self._assert_saved_without_marks(repo, crate)

    def test_an_entity_given_to_the_replacement_stays(self):
        repo, crate = self._crate(needs_mark=True)
        self._replace_box(crate, marks=[Mark(name="m2")])

        with UnitOfWork():
            repo.add(crate)
            [event] = crate._events
            assert [[mark.name for mark in box.marks] for box in event.boxes] == [
                ["m2"]
            ]

        assert _marks_by_box(crate) == {"b2": ["m2"]}
        assert _marks_by_box(repo.get(crate.id)) == {"b2": ["m2"]}
        assert _stored_names(Mark) == ["m2"]

    def test_an_edit_to_a_loaded_entity_is_discarded(self):
        repo, crate = self._crate()
        box = self._replace_box(crate)
        [mark] = box.marks
        mark.name = "edited"
        mark.notes.append(Note(name="added"))

        with UnitOfWork():
            repo.add(crate)
            self._assert_saved_without_marks(repo, crate)

        assert _stored_names(Note) == []

    def test_an_edit_to_a_loaded_entity_given_to_the_replacement_is_stored(self):
        repo, crate = self._crate()
        box = self._replace_box(crate)
        [mark] = box.marks
        mark.name = "edited"
        box.marks.clear()
        box.marks.extend([mark])

        repo.add(crate)

        assert _marks_by_box(crate) == {"b2": ["edited"]}
        assert _marks_by_box(repo.get(crate.id)) == {"b2": ["edited"]}
        assert _stored_names(Mark) == ["edited"]

    def test_an_edit_to_a_loaded_single_child_given_to_the_replacement_is_stored(self):
        order = Order(lines=[Line(name="a", cover=Cover(name="c1"))])
        _add(order)
        order = _load(order)
        line = _line(order, "a")
        order.lines.remove(line)
        replacement = Line(id=line.id, name="a2")
        order.lines.append(replacement)
        cover = replacement.cover
        cover.name = "edited"
        replacement.cover = cover

        _add(order)

        assert _line(_load(order), "a2").cover.name == "edited"
        assert _stored_names(Cover) == ["edited"]

    def test_a_new_entity_given_to_the_replacement_drops_its_loaded_entities(self):
        repo = current_domain.repository_for(Crate)
        mark = Mark(name="m1", notes=[Note(name="n1")])
        crate = Crate(boxes=[Box(text="b1", marks=[mark])])
        repo.add(crate)
        crate = repo.get(crate.id)
        new_mark = Mark(id=mark.id, name="m2")
        self._replace_box(crate, marks=[new_mark])
        assert [note.name for note in new_mark.notes] == ["n1"]

        with UnitOfWork():
            repo.add(crate)
            [event] = crate._events
            [box] = event.boxes
            assert [(mark.name, mark.notes) for mark in box.marks] == [("m2", [])]

        assert new_mark.notes == []
        assert _marks_by_box(repo.get(crate.id)) == {"b2": ["m2"]}
        assert _stored_names(Note) == []

    def test_identity_removed_from_another_box_is_not_checked(self):
        repo = current_domain.repository_for(Crate)
        boxes = [Box(marks=[Mark(notes=[Note(name="n1")])]) for _ in range(2)]
        crate = Crate(needs_note=True, boxes=boxes)
        repo.add(crate)
        crate = repo.get(crate.id)
        # The save reaches the boxes in this order, so the old row is deleted first.
        source, target = crate.boxes

        [moved] = source.marks
        source.marks.remove(moved)
        # The target box has a removal of its own, for another identity.
        target.marks.remove(target.marks[0])
        new_mark = Mark(id=moved.id, name="m3")
        target.marks.append(new_mark)
        repo.add(crate)

        assert [note.name for note in new_mark.notes] == ["n1"]
        assert (_stored_names(Mark), _stored_names(Note)) == (["m3"], [])
        with pytest.raises(ValidationError) as error:
            repo.get(crate.id)
        assert error.value.messages == {"boxes": ["needs a note"]}

    def test_identity_removed_from_a_box_saved_later_is_refused(self):
        repo = current_domain.repository_for(Crate)
        crate = Crate(boxes=[Box(), Box(marks=[Mark(notes=[Note(name="n1")])])])
        repo.add(crate)
        crate = repo.get(crate.id)
        # The save reaches the boxes in this order, so the old row still exists.
        target, source = sorted(crate.boxes, key=lambda box: len(box.marks))
        crate.boxes = [target, source]

        [moved] = source.marks
        source.marks.remove(moved)
        target.marks.append(Mark(id=moved.id, name="m2"))

        with pytest.raises(ValidationError, match="already present"):
            repo.add(crate)
        assert (_stored_names(Mark), _stored_names(Note)) == (["m"], ["n1"])

    def test_identity_removed_from_another_box_is_checked_under_a_replacement(self):
        repo = current_domain.repository_for(Crate)
        boxes = [
            Box(text=text, marks=[Mark(name=f"m-{text}", notes=[Note(name=text)])])
            for text in ("b1", "other")
        ]
        crate = Crate(needs_note=True, boxes=boxes)
        repo.add(crate)
        crate = repo.get(crate.id)
        [source] = [box for box in crate.boxes if box.text == "other"]
        [moved] = source.marks
        source.marks.remove(moved)
        new_mark = Mark(id=moved.id, name="m2")
        self._replace_box(crate, marks=[new_mark])
        assert [note.name for note in new_mark.notes] == ["other"]

        with pytest.raises(ValidationError) as error:
            repo.add(crate)

        assert error.value.messages == {"boxes": ["needs a note"]}
        assert _marks_by_box(repo.get(crate.id)) == {
            "b1": ["m-b1"],
            "other": ["m-other"],
        }

    def test_a_replacement_in_a_list_of_a_stored_child_drops_the_loaded_entities(self):
        line = Line(name="a", parts=[Part(name="x", stamps=[Stamp(name="s")])])
        order = Order(lines=[line])
        _add(order)
        order = _load(order)
        line = _line(order, "a")
        [part] = line.parts

        line.parts.remove(part)
        replacement = Part(id=part.id, name="x2")
        line.parts.append(replacement)
        assert [stamp.name for stamp in replacement.stamps] == ["s"]
        _add(order)

        assert replacement.stamps == []
        _assert_stored(order, {"a": ["x2"]})
        assert _stored_names(Stamp) == []
