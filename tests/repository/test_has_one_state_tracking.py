import pytest

from protean import Aggregate, Entity, UnitOfWork, invariant
from protean.exceptions import ValidationError
from protean.fields import field
from protean.utils.globals import current_domain

from .child_entities import Comment, Post, PostMeta

_MODULE = "tests.repository.test_has_one_state_tracking"


class Order(Aggregate):
    name: str = "o"
    note: "Note | None" = None


class Note(Entity, part_of=Order):
    text: str = "n"
    tags: list["Tag"] = field(default_factory=list)
    stamp: "Stamp | None" = None


class Tag(Entity, part_of=Note):
    name: str = "t"


class Stamp(Entity, part_of=Note):
    name: str = "s"
    seals: list["Seal"] = field(default_factory=list)


class Seal(Entity, part_of=Stamp):
    name: str = "w"


class Parcel(Aggregate, fact_events=True):
    needs_mark: bool = False
    label: "Label | None" = None

    @invariant.post
    def label_must_have_a_mark(self):
        if self.needs_mark and self.label and not self.label.marks:
            raise ValidationError({"label": ["needs a mark"]})


class Label(Entity, part_of=Parcel):
    text: str = "l"
    marks: list["Mark"] = field(default_factory=list)


class Mark(Entity, part_of=Label):
    name: str = "m"


class Binder(Aggregate):
    front: "Page | None" = field(default=None, via="front_id")
    back: "Page | None" = field(default=None, via="back_id")


class Page(Entity, part_of=Binder):
    text: str = "p"
    seal: "PageSeal | None" = None


class PageSeal(Entity, part_of=Page):
    name: str = "ps"


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(PostMeta)
    test_domain.register(Comment)
    orders = (Order, Note, Tag, Stamp, Seal)
    for element in (*orders, Parcel, Label, Mark, Binder, Page, PageSeal):
        test_domain.register(element)
    test_domain.init(traverse=False)


def _save(order):
    current_domain.repository_for(Order).add(order)


def _load(order):
    return current_domain.repository_for(Order).get(order.id)


def _load_note(order):
    """Load the note of ``order`` with the entities under it through its own DAO, so no aggregate holds it."""
    note = current_domain.repository_for(Note)._dao.get(order.note.id)
    # Reading a field loads it now, before the test changes the rows.
    assert note.tags and note.stamp.seals
    return note


def _stored(cls, attribute="name"):
    items = current_domain.repository_for(cls)._dao.query.all().items
    return sorted(getattr(item, attribute) for item in items)


def _assert_stored(order, *, text, tags=(), stamp=None, seals=()):
    """Check the rows of each child class, and the reloaded order."""
    assert _stored(Note, "text") == ([] if text is None else [text])
    assert _stored(Tag) == sorted(tags)
    assert _stored(Stamp) == ([] if stamp is None else [stamp])
    assert _stored(Seal) == sorted(seals)

    note = _load(order).note
    if text is None:
        assert note is None
        return
    assert note.text == text
    assert sorted(tag.name for tag in note.tags) == sorted(tags)
    if stamp is None:
        assert note.stamp is None
    else:
        assert note.stamp.name == stamp
        assert sorted(seal.name for seal in note.stamp.seals) == sorted(seals)


def _assign(order, note):
    order.note = note


def _assign_after_none(order, note):
    order.note = None
    order.note = note


both_ways_to_assign = pytest.mark.parametrize("assign", [_assign, _assign_after_none])


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestHasOneUpdateStateTracking:
    @pytest.fixture
    def post_with_meta(self, test_domain):
        post = Post(title="Test", slug="test", content="Hello")
        post.post_meta = PostMeta(likes=10)
        return test_domain.repository_for(Post).add(post)

    def test_update_same_has_one_child_persists_changes(
        self, test_domain, post_with_meta
    ):
        post_repo = current_domain.repository_for(Post)

        # The child field records an "UPDATED" change when the test assigns the
        # changed child again.
        post = post_repo.get(post_with_meta.id)
        meta = post.post_meta
        meta.likes = 42
        post.post_meta = meta

        post_repo.add(post)

        refreshed = post_repo.get(post_with_meta.id)
        assert refreshed.post_meta is not None
        assert refreshed.post_meta.likes == 42

    def test_replace_has_one_child_with_new_instance(self, test_domain, post_with_meta):
        post_repo = current_domain.repository_for(Post)

        post = post_repo.get(post_with_meta.id)
        old_meta_id = post.post_meta.id

        post.post_meta = PostMeta(likes=99)
        post_repo.add(post)

        refreshed = post_repo.get(post_with_meta.id)
        assert refreshed.post_meta is not None
        assert refreshed.post_meta.likes == 99
        assert refreshed.post_meta.id != old_meta_id

    def test_direct_child_mutation_without_reassignment(
        self, test_domain, post_with_meta
    ):
        post_repo = current_domain.repository_for(Post)

        post = post_repo.get(post_with_meta.id)
        post.post_meta.likes = 77
        assert post.post_meta.state_.is_changed

        post_repo.add(post)

        refreshed = post_repo.get(post_with_meta.id)
        assert refreshed.post_meta.likes == 77

    @pytest.fixture
    def order(self, test_domain):
        """Load a stored order: note ``n1`` with tag ``t1``, stamp ``s1`` and seal ``w1``."""
        stamp = Stamp(name="s1", seals=[Seal(name="w1")])
        order = Order(note=Note(text="n1", tags=[Tag(name="t1")], stamp=stamp))
        _save(order)
        return _load(order)

    @both_ways_to_assign
    def test_new_object_with_the_stored_identity_replaces_the_child(
        self, order, assign
    ):
        note_id = order.note.id
        assign(order, Note(id=note_id, text="n2"))
        _save(order)

        _assert_stored(order, text="n2")
        assert _load(order).note.id == note_id
        assert order.note.tags == []
        assert order.note.stamp is None

    def test_stored_child_assigned_back_after_none_keeps_its_entities(self, order):
        _assign_after_none(order, order.note)
        _save(order)

        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])

    def test_stored_child_edited_in_place_keeps_its_entities(self, order):
        order.note.text = "n2"
        _save(order)

        _assert_stored(order, text="n2", tags=["t1"], stamp="s1", seals=["w1"])

    def test_replacement_stores_only_the_entities_it_brings(self, order):
        order.note = Note(
            id=order.note.id,
            text="n2",
            tags=[Tag(name="t2")],
            stamp=Stamp(name="s2", seals=[Seal(name="w2")]),
        )
        _save(order)

        _assert_stored(order, text="n2", tags=["t2"], stamp="s2", seals=["w2"])

    def test_enclosed_entities_can_reuse_the_stored_identities(self, order):
        old = order.note
        order.note = Note(
            id=old.id,
            text="n2",
            tags=[Tag(id=old.tags[0].id, name="t2")],
            stamp=Stamp(id=old.stamp.id, name="s2"),
        )
        _save(order)

        _assert_stored(order, text="n2", tags=["t2"], stamp="s2")
        assert order.note.stamp.seals == []

        # The seal that the stamp loaded has no row, so writing it would raise.
        order.note.stamp = None
        _save(order)
        _assert_stored(order, text="n2", tags=["t2"])

    def test_entity_added_to_the_replacement_is_stored_without_the_loaded_one(
        self, order
    ):
        order.note = Note(id=order.note.id, text="n2")
        assert [tag.name for tag in order.note.tags] == ["t1"]
        order.note.tags.append(Tag(name="t2"))
        _save(order)

        assert [tag.name for tag in order.note.tags] == ["t2"]
        _assert_stored(order, text="n2", tags=["t2"])

    def test_stored_child_assigned_back_over_a_replacement_stays(self, order):
        old = order.note
        order.note = Note(id=old.id, text="n2")
        order.note = old
        _save(order)

        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])

    def test_none_after_a_replacement_deletes_every_row(self, order):
        order.note = Note(id=order.note.id, text="n2")
        order.note = None
        _save(order)

        _assert_stored(order, text=None)

    def test_last_of_two_replacements_is_stored(self, order):
        note_id = order.note.id
        order.note = Note(id=note_id, text="n2", tags=[Tag(name="t2")])
        order.note = Note(id=note_id, text="n3", tags=[Tag(name="t3")])
        _save(order)

        _assert_stored(order, text="n3", tags=["t3"])

    def test_loaded_copy_of_the_stored_child_deletes_nothing(self, order):
        order.note = _load_note(order)
        _save(order)

        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])

    @both_ways_to_assign
    @pytest.mark.parametrize("edited", [False, True])
    def test_outdated_copy_of_the_stored_child_leaves_the_enclosed_rows(
        self, order, assign, edited
    ):
        copy = _load_note(order)
        assert [tag.name for tag in copy.tags] == ["t1"]
        order.note.tags.remove(order.note.tags[0])
        order.note.tags.append(Tag(name="t2"))
        _save(order)

        current = _load(order)
        if edited:
            copy.text = "n2"
        assert copy.state_.is_changed is edited
        assign(current, copy)
        _save(current)

        text = "n2" if edited else "n1"
        _assert_stored(order, text=text, tags=["t2"], stamp="s1", seals=["w1"])

    @pytest.mark.parametrize("text", [None, "n3"])
    def test_a_saved_replacement_can_be_removed_or_replaced(self, order, text):
        note_id = order.note.id
        order.note = Note(id=note_id, text="n2")
        _save(order)

        order.note = None if text is None else Note(id=note_id, text=text)
        _save(order)

        _assert_stored(order, text=text)

    def test_edits_of_loaded_entities_are_dropped_with_their_rows(self, order):
        order.note = Note(id=order.note.id, text="n2")
        order.note.tags[0].name = "edited"
        order.note.stamp.name = "edited"
        _save(order)

        _assert_stored(order, text="n2")

    def test_loaded_entities_given_to_the_replacement_are_stored(self, order):
        order.note = Note(id=order.note.id, text="n2")
        tag, stamp = order.note.tags[0], order.note.stamp
        tag.name, stamp.name = "t2", "s2"
        order.note.add_tags(tag)
        order.note.stamp = stamp
        _save(order)

        _assert_stored(order, text="n2", tags=["t2"], stamp="s2", seals=["w1"])

    @pytest.mark.parametrize("give_tag", ["add", "assign"])
    @pytest.mark.parametrize("after_none", [False, True])
    def test_unchanged_loaded_entities_given_to_the_replacement_are_stored(
        self, order, give_tag, after_none
    ):
        note = order.note = Note(id=order.note.id, text="n2")
        tag, stamp = note.tags[0], note.stamp
        if give_tag == "add":
            note.add_tags(tag)
        else:
            note.tags = [tag]
        if after_none:
            note.stamp = None
        note.stamp = stamp
        _save(order)

        _assert_stored(order, text="n2", tags=["t1"], stamp="s1", seals=["w1"])

        # The rows exist, so a later edit updates them.
        note.tags[0].name, note.stamp.name = "t2", "s2"
        _save(order)
        _assert_stored(order, text="n2", tags=["t2"], stamp="s2", seals=["w1"])

    def test_loaded_copies_given_to_the_replacement_are_stored(self, order):
        copy = _load_note(order)
        order.note = Note(id=order.note.id, text="n2")
        order.note.add_tags(list(copy.tags))
        order.note.stamp = copy.stamp
        _save(order)

        _assert_stored(order, text="n2", tags=["t1"], stamp="s1", seals=["w1"])

    def test_given_entities_are_stored_by_a_retry_after_rollback(self, order):
        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                note = order.note = Note(id=order.note.id, text="n2")
                note.tags = list(note.tags)
                note.stamp = note.stamp
                _save(order)
                raise RuntimeError("roll back")
        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])

        _save(order)
        _assert_stored(order, text="n2", tags=["t1"], stamp="s1", seals=["w1"])

    @pytest.mark.parametrize("from_copy", [False, True])
    def test_entities_carried_from_the_stored_child_stay_stored(self, order, from_copy):
        if from_copy:
            source = _load_note(order)
            order.note = Note(
                id=source.id, text="n2", tags=list(source.tags), stamp=source.stamp
            )
        else:
            # The order holds the entities, so it takes the new note first.
            source = order.note
            order.note = Note(id=source.id, text="n2")
            order.note.add_tags(list(source.tags))
            order.note.stamp = source.stamp
        _save(order)

        assert [tag.name for tag in order.note.tags] == ["t1"]
        _assert_stored(order, text="n2", tags=["t1"], stamp="s1", seals=["w1"])

        order.note.stamp.name = "s2"
        _save(order)
        _assert_stored(order, text="n2", tags=["t1"], stamp="s2", seals=["w1"])

    def test_retry_after_rollback_of_a_saved_replacement(self, order):
        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                order.note = Note(id=order.note.id, text="n2")
                _save(order)
                raise RuntimeError("roll back")
        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])

        _save(order)
        _assert_stored(order, text="n2")

    def test_retry_after_rollback_of_a_saved_none_and_a_replacement(self, order):
        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                note_id = order.note.id
                order.note = None
                _save(order)
                order.note = Note(id=note_id, text="n2")
                raise RuntimeError("roll back")
        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])

        _save(order)
        _assert_stored(order, text="n2")

    @pytest.mark.parametrize("same_identity", [True, False])
    def test_retry_after_rollback_of_an_edited_child_that_was_assigned_back(
        self, order, same_identity
    ):
        old = order.note
        order.note = Note(id=old.id, text="n2") if same_identity else Note(text="n2")
        _save(order)

        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                order.note = old
                _save(order)
                old.text = "n3"
                raise RuntimeError("roll back")
        _assert_stored(order, text="n2")

        _save(order)
        _assert_stored(order, text="n3", tags=["t1"], stamp="s1", seals=["w1"])

    @pytest.mark.parametrize("one_unit_of_work", [False, True])
    def test_removed_child_assigned_back_twice_after_a_save_is_stored(
        self, order, one_unit_of_work
    ):
        def remove_and_assign_back():
            note = order.note
            order.note = None
            _save(order)
            order.note = note
            order.note = note
            _save(order)

        if one_unit_of_work:
            with UnitOfWork():
                remove_and_assign_back()
        else:
            remove_and_assign_back()

        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])

    def test_removed_enclosed_child_assigned_back_twice_after_a_save_is_stored(
        self, order
    ):
        stamp = order.note.stamp
        order.note.stamp = None
        _save(order)
        order.note.stamp = stamp
        order.note.stamp = stamp
        _save(order)

        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])

    @pytest.mark.parametrize("text", [None, "n2"])
    def test_removed_child_assigned_back_can_be_removed_or_replaced(self, order, text):
        note = order.note
        order.note = None
        _save(order)
        order.note = note
        order.note = None if text is None else Note(text=text)
        _save(order)

        _assert_stored(order, text=text)

    def test_loaded_tag_added_beside_a_new_tag_with_its_identity(self, order):
        tag = order.note.tags[0]
        order.note = Note(id=order.note.id, text="n2", tags=[Tag(id=tag.id, name="t2")])
        order.note.add_tags(tag)
        _save(order)

        _assert_stored(order, text="n2", tags=["t2"])

    @pytest.mark.parametrize("give_loaded_first", [False, True])
    def test_new_entities_replace_the_loaded_ones_with_their_identities(
        self, order, give_loaded_first
    ):
        note = order.note = Note(id=order.note.id, text="n2")
        tag, stamp = note.tags[0], note.stamp
        if give_loaded_first:
            note.add_tags(tag)
            note.stamp = stamp
        note.add_tags(Tag(id=tag.id, name="t2"))
        note.stamp = Stamp(id=stamp.id, name="s2")
        assert [tag.name for tag in note.tags] == ["t2"]
        _save(order)

        assert [tag.name for tag in note.tags] == ["t2"]
        _assert_stored(order, text="n2", tags=["t2"], stamp="s2")

    def test_first_child_assigned_back_after_sharing_its_stamp(self, order):
        old = order.note
        order.note = Note(id=old.id, text="n2")
        order.note.stamp = old.stamp
        _save(order)
        _assert_stored(order, text="n2", stamp="s1", seals=["w1"])

        order.note = old
        _save(order)
        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])

    def test_rollback_shows_the_stored_entities_again(self, order):
        order.note = Note(id=order.note.id, text="n2")
        assert (order.note.tags[0].name, order.note.stamp.name) == ("t1", "s1")
        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                _save(order)
                assert order.note.tags == []
                assert order.note.stamp is None
                order.note.tags.append(Tag(name="t2"))
                raise RuntimeError("roll back")

        assert [tag.name for tag in order.note.tags] == ["t1", "t2"]
        assert order.note.stamp.name == "s1"

        # The caller now gives the stamp, so the save keeps it.
        order.note.stamp = order.note.stamp
        _save(order)
        _assert_stored(order, text="n2", tags=["t2"], stamp="s1", seals=["w1"])

    @pytest.mark.parametrize("given", ["a", "b", "c"])
    def test_rollback_keeps_the_order_of_the_loaded_tags(self, order, given):
        order.note = Note(text="n1", tags=[Tag(name=name) for name in "abc"])
        _save(order)
        order = _load(order)
        note = order.note = Note(id=order.note.id, text="n2")
        names = [tag.name for tag in note.tags]
        note.add_tags(next(tag for tag in note.tags if tag.name == given))

        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                _save(order)
                assert [tag.name for tag in note.tags] == [given]
                raise RuntimeError("roll back")

        assert [tag.name for tag in note.tags] == names

    def test_replacement_assigned_again_after_a_saved_none(self, order):
        note = order.note = Note(id=order.note.id, text="n2")
        assert (note.tags[0].name, note.stamp.name) == ("t1", "s1")
        order.note = None
        _save(order)
        order.note = note
        _save(order)

        assert note.tags == []
        assert note.stamp is None
        _assert_stored(order, text="n2")

    @pytest.fixture
    def other(self, order):
        """Load a second stored order with the same names as ``order``."""
        stamp = Stamp(name="s1", seals=[Seal(name="w1")])
        other = Order(note=Note(text="n1", tags=[Tag(name="t1")], stamp=stamp))
        _save(other)
        return _load(other)

    def test_stored_stamp_of_another_note_can_be_replaced_before_the_save(
        self, order, other
    ):
        order.note = Note(id=order.note.id, text="n2", stamp=_load_note(other).stamp)
        order.note.stamp = Stamp(name="s2")
        _save(order)

        assert _load(order).note.stamp.name == "s2"
        assert _stored(Stamp) == ["s2"]

    def test_stored_stamp_of_another_note_keeps_its_row(self, order, other):
        stamp_id = other.note.stamp.id
        order.note = Note(id=order.note.id, text="n2", stamp=_load_note(other).stamp)
        _save(order)

        stamp = _load(order).note.stamp
        assert (stamp.id, stamp.name) == (stamp_id, "s1")
        assert [seal.name for seal in stamp.seals] == ["w1"]
        assert _stored(Stamp) == ["s1"]

    def test_stored_note_of_another_order_keeps_its_entities_in_memory(
        self, order, other
    ):
        order.note = _load_note(other)
        _save(order)
        _save(order)

        assert [tag.name for tag in order.note.tags] == ["t1"]
        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])

    def test_copy_keeps_its_rows_after_a_rollback_of_a_replacement_with_its_tags(
        self, order
    ):
        copy = _load_note(order)
        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                order.note = Note(
                    id=copy.id, text="n2", tags=list(copy.tags), stamp=copy.stamp
                )
                _save(order)
                raise RuntimeError("roll back")

        order.note = copy
        _save(order)
        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])


@pytest.mark.database
@pytest.mark.usefixtures("db")
def test_new_child_takes_the_enclosed_entity_of_another_field():
    repo = current_domain.repository_for(Binder)
    binder = Binder(front=Page(text="f", seal=PageSeal(name="s")), back=Page(text="b"))
    repo.add(binder)
    binder = repo.get(binder.id)

    binder.back = Page(text="b2")
    binder.back.seal = binder.front.seal
    repo.add(binder)

    stored = repo.get(binder.id)
    assert stored.front.seal is None
    assert (stored.back.text, stored.back.seal.name) == ("b2", "s")
    assert _stored(PageSeal) == ["s"]


@pytest.mark.database
@pytest.mark.usefixtures("db")
@pytest.mark.parametrize("target, source", [("back", "front"), ("front", "back")])
def test_replacement_with_the_stored_identity_takes_the_entity_of_another_field(
    target, source
):
    repo = current_domain.repository_for(Binder)
    binder = Binder(front=Page(text="p1"), back=Page(text="p1"))
    getattr(binder, source).seal = PageSeal(name="s")
    repo.add(binder)
    binder = repo.get(binder.id)
    page_id, seal = getattr(binder, target).id, getattr(binder, source).seal

    setattr(binder, target, Page(id=page_id, text="p2"))
    getattr(binder, target).seal = seal
    repo.add(binder)

    stored = repo.get(binder.id)
    assert getattr(stored, source).seal is None
    page = getattr(stored, target)
    assert (page.id, page.text, page.seal.id) == (page_id, "p2", seal.id)
    assert _stored(PageSeal) == ["s"]


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestReplacementIsCheckedAndReportedAsStored:
    def _parcel(self, **values):
        repo = current_domain.repository_for(Parcel)
        parcel = Parcel(label=Label(text="l1", marks=[Mark(name="m1")]), **values)
        repo.add(parcel)
        return repo, repo.get(parcel.id)

    def test_save_refuses_a_replacement_that_breaks_an_invariant_as_stored(self):
        repo, parcel = self._parcel(needs_mark=True)
        label = parcel.label = Label(id=parcel.label.id, text="l2")

        with pytest.raises(ValidationError) as error:
            repo.add(parcel)
        assert error.value.messages == {"label": ["needs a mark"]}
        stored = repo.get(parcel.id).label
        assert (stored.text, [mark.name for mark in stored.marks]) == ("l1", ["m1"])

        # A retry is refused too, until the label gets a mark of its own.
        assert [mark.name for mark in label.marks] == ["m1"]
        with pytest.raises(ValidationError):
            repo.add(parcel)
        label.marks.append(Mark(name="m2"))
        repo.add(parcel)
        stored = repo.get(parcel.id).label
        assert (stored.text, [mark.name for mark in stored.marks]) == ("l2", ["m2"])

    def test_fact_event_lists_only_the_entities_that_the_save_stores(self):
        repo, parcel = self._parcel()
        parcel.label = Label(id=parcel.label.id, text="l2")
        assert [mark.name for mark in parcel.label.marks] == ["m1"]

        with UnitOfWork():
            repo.add(parcel)
            [event] = parcel._events
            assert event.label.text == "l2"
            assert event.label.marks == []
