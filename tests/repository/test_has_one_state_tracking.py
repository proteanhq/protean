import pytest

from protean import Aggregate, Entity, UnitOfWork, invariant
from protean.exceptions import ValidationError
from protean.fields import field
from protean.fields.association import _HasOne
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


class Department(Aggregate):
    # The association with ``via`` comes first on purpose.
    deputy = _HasOne("Manager", via="deputy_of")
    head = _HasOne("Manager")
    acting = _HasOne("Manager", via="acting_of")
    assistant = _HasOne("Assistant")
    former: list["Manager"] = field(default_factory=list, via="former_of")


class Manager(Entity, part_of=Department):
    name: str | None = None
    deputy_of: str | None = None
    acting_of: str | None = None
    badges: list["Badge"] = field(default_factory=list)


class Badge(Entity, part_of=Manager):
    name: str = "b"


class Assistant(Entity, part_of=Department):
    name: str | None = None


class Company(Aggregate):
    office: "Office | None" = None
    branches: list["Office"] = field(default_factory=list, via="branch_of")


class Office(Entity, part_of=Company):
    name: str = "o"
    second = _HasOne("Clerk", via="second_of")
    first = _HasOne("Clerk")


class Clerk(Entity, part_of=Office):
    name: str | None = None
    second_of: str | None = None
    spare = _HasOne("Key", via="spare_of")
    main = _HasOne("Key")


class Key(Entity, part_of=Clerk):
    name: str | None = None
    spare_of: str | None = None


class MasterKey(Key, part_of=Clerk):
    grade: str | None = None


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(PostMeta)
    test_domain.register(Comment)
    orders = (Order, Note, Tag, Stamp, Seal)
    shared = (Department, Manager, Badge, Assistant)
    offices = (Company, Office, Clerk, Key, MasterKey)
    others = (Parcel, Label, Mark, Binder, Page, PageSeal)
    for element in (*orders, *others, *shared, *offices):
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
        order.note.tags = [tag]
        order.note.stamp = stamp
        _save(order)

        _assert_stored(order, text="n2", tags=["t2"], stamp="s2", seals=["w1"])

    @pytest.mark.parametrize("after_none", [False, True])
    def test_unchanged_loaded_entities_given_to_the_replacement_are_stored(
        self, order, after_none
    ):
        note = order.note = Note(id=order.note.id, text="n2")
        tag, stamp = note.tags[0], note.stamp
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
        order.note.tags.clear()
        order.note.tags.extend(copy.tags)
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
            order.note.tags.clear()
            order.note.tags.extend(source.tags)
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

    @pytest.mark.parametrize("give_loaded_first", [False, True])
    def test_new_entities_replace_the_loaded_ones_with_their_identities(
        self, order, give_loaded_first
    ):
        note = order.note = Note(id=order.note.id, text="n2")
        tag, stamp = note.tags[0], note.stamp
        if give_loaded_first:
            note.tags = [tag]
            note.stamp = stamp
        note.tags.remove(tag)
        note.tags.append(Tag(id=tag.id, name="t2"))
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


def _set_directly(owner, name, child):
    setattr(owner, name, child)


def _set_after_none(owner, name, child):
    setattr(owner, name, None)
    setattr(owner, name, child)


both_fields = pytest.mark.parametrize(
    "assigned, other", [("head", "deputy"), ("deputy", "head")]
)
both_ways_to_set = pytest.mark.parametrize("assign", [_set_directly, _set_after_none])


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestNewObjectWithTheIdentityOfAChildInTwoFields:
    def _department(self, *names):
        """Load a stored department whose fields ``names`` hold one manager ``m`` with badge ``b1``."""
        department = Department()
        manager = Manager(name="m", badges=[Badge(name="b1")])
        for name in names:
            setattr(department, name, manager)
        self._save(department)
        return self._load(department)

    def _save(self, department):
        current_domain.repository_for(Department).add(department)

    def _load(self, department):
        return current_domain.repository_for(Department).get(department.id)

    def _assert_stored(self, department, *, badges=(), **names):
        """Check the name of the manager in each field, and every manager and badge row."""
        stored = self._load(department)
        held = {name: getattr(stored, name) for name in ("head", "deputy")}
        found = {name: child and child.name for name, child in held.items()}
        assert found == {"head": None, "deputy": None, **names}
        rows = {child.id: child.name for child in held.values() if child}
        assert _stored(Manager) == sorted(rows.values())
        assert _stored(Badge) == sorted(badges)

    def _assert_refused(self, department, assigned, other):
        with pytest.raises(ValidationError) as error:
            self._save(department)
        message = (
            f"`{assigned}` holds a new Manager with the identity of the stored Manager "
            f"that `{other}` holds on Department. Assign the new Manager to both "
            f"`{assigned}` and `{other}`, or set `{other}` to `None`."
        )
        assert error.value.messages == {assigned: [message]}

    @both_fields
    @both_ways_to_set
    def test_save_refuses_it_in_one_field(self, assigned, other, assign):
        department = self._department("head", "deputy")
        version = department._version
        new = Manager(id=department.head.id, name="n2")
        assign(department, assigned, new)

        self._assert_refused(department, assigned, other)

        self._assert_stored(department, head="m", deputy="m", badges=["b1"])
        assert self._load(department)._version == version

    @both_fields
    def test_save_refuses_it_in_an_empty_field(self, assigned, other):
        department = self._department(other)
        new = Manager(id=getattr(department, other).id, name="n2")
        setattr(department, assigned, new)

        self._assert_refused(department, assigned, other)

        self._assert_stored(department, **{other: "m"}, badges=["b1"])

    @both_fields
    def test_refusal_inside_a_unit_of_work_writes_nothing(self, assigned, other):
        department = self._department("head", "deputy")
        version = department._version
        setattr(department, assigned, Manager(id=department.head.id, name="n2"))

        with UnitOfWork():
            self._assert_refused(department, assigned, other)

        self._assert_stored(department, head="m", deputy="m", badges=["b1"])
        assert self._load(department)._version == version

    @both_fields
    @pytest.mark.parametrize("stored_in", ["both", "assigned", "other"])
    @pytest.mark.parametrize("remedy", ["share", "clear"])
    @pytest.mark.parametrize("other_first", [False, True])
    def test_each_remedy_stores_the_new_object(
        self, assigned, other, stored_in, remedy, other_first
    ):
        holders = {"both": (assigned, other), "assigned": [assigned], "other": [other]}
        department = self._department(*holders[stored_in])
        manager = department.head or department.deputy
        new = Manager(id=manager.id, name="n2", badges=[Badge(name="b2")])
        changes = [(assigned, new), (other, new if remedy == "share" else None)]
        for name, child in reversed(changes) if other_first else changes:
            setattr(department, name, child)
        self._save(department)

        expected = {assigned: "n2", other: "n2" if remedy == "share" else None}
        self._assert_stored(department, **expected, badges=["b2"])

        # The object in memory matches its rows, so a later edit updates them.
        new.name = "n3"
        self._save(department)
        expected = {name: value and "n3" for name, value in expected.items()}
        self._assert_stored(department, **expected, badges=["b2"])

    @both_fields
    @pytest.mark.parametrize("stored_in", ["both", "other"])
    @pytest.mark.parametrize("remedy", ["share", "clear"])
    def test_each_remedy_works_after_a_refusal(
        self, assigned, other, stored_in, remedy
    ):
        department = self._department(
            *((assigned, other) if stored_in == "both" else [other])
        )
        new = Manager(id=getattr(department, other).id, name="n2")
        setattr(department, assigned, new)
        self._assert_refused(department, assigned, other)

        setattr(department, other, new if remedy == "share" else None)
        self._save(department)

        expected = {assigned: "n2", other: "n2" if remedy == "share" else None}
        self._assert_stored(department, **expected)

    @both_fields
    @pytest.mark.parametrize("remedy", ["share", "clear"])
    def test_retry_after_a_rollback_stores_the_new_object(
        self, assigned, other, remedy
    ):
        department = self._department(other)
        new = Manager(id=getattr(department, other).id, name="n2")
        setattr(department, assigned, new)
        setattr(department, other, new if remedy == "share" else None)
        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                self._save(department)
                raise RuntimeError("roll back")
        self._assert_stored(department, **{other: "m"}, badges=["b1"])

        self._save(department)
        expected = {assigned: "n2", other: "n2" if remedy == "share" else None}
        self._assert_stored(department, **expected)

    def _department_with_two_managers(self):
        """Load a stored department whose ``head`` and ``deputy`` hold two managers with a badge each."""
        department = Department(
            head=Manager(name="h", badges=[Badge(name="bh")]),
            deputy=Manager(name="d", badges=[Badge(name="bd")]),
        )
        self._save(department)
        return self._load(department)

    @both_fields
    @pytest.mark.parametrize("remedy", ["share", "clear"])
    @pytest.mark.parametrize("refused_first", [False, True])
    def test_each_remedy_replaces_a_different_stored_child(
        self, assigned, other, remedy, refused_first
    ):
        department = self._department_with_two_managers()
        new = Manager(
            id=getattr(department, other).id, name="n2", badges=[Badge(name="b2")]
        )
        setattr(department, assigned, new)
        if refused_first:
            self._assert_refused(department, assigned, other)
        setattr(department, other, new if remedy == "share" else None)
        self._save(department)

        expected = {assigned: "n2", other: "n2" if remedy == "share" else None}
        self._assert_stored(department, **expected, badges=["b2"])

    def test_two_new_objects_swap_the_stored_identities(self):
        department = self._department_with_two_managers()
        head_id, deputy_id = department.head.id, department.deputy.id
        department.head = Manager(id=deputy_id, name="h2")
        department.deputy = Manager(id=head_id, name="d2")
        self._save(department)

        self._assert_stored(department, head="h2", deputy="d2")
        stored = self._load(department)
        assert (stored.head.id, stored.deputy.id) == (deputy_id, head_id)

    @both_fields
    @pytest.mark.parametrize("move_first", [False, True])
    def test_new_object_takes_the_field_of_a_child_that_moves(
        self, assigned, other, move_first
    ):
        department = self._department_with_two_managers()
        moving = getattr(department, assigned)
        new = Manager(id=getattr(department, other).id, name="n2")
        changes = [(assigned, new), (other, moving)]
        for name, child in reversed(changes) if move_first else changes:
            setattr(department, name, child)
        self._save(department)

        expected = {assigned: "n2", other: assigned[0]}
        self._assert_stored(department, **expected, badges=["b" + assigned[0]])

    @both_fields
    def test_retry_after_two_saves_in_a_rolled_back_unit_of_work(self, assigned, other):
        department = self._department(assigned)
        new = Manager(id=getattr(department, assigned).id, name="n2")
        setattr(department, assigned, new)
        with pytest.raises(RuntimeError, match="roll back"):
            with UnitOfWork():
                self._save(department)
                setattr(department, other, new)
                self._save(department)
                raise RuntimeError("roll back")
        self._assert_stored(department, **{assigned: "m"}, badges=["b1"])

        self._save(department)
        self._assert_stored(department, head="n2", deputy="n2")

    @pytest.mark.parametrize("assigned", ["head", "deputy", "acting"])
    def test_every_other_field_needs_the_new_object(self, assigned):
        names = ("head", "deputy", "acting")
        department = self._department(*names)
        new = Manager(id=department.head.id, name="n2")
        setattr(department, assigned, new)
        others = [name for name in names if name != assigned]
        while others:
            # The error names one pair of fields, so each save asks for one more field.
            with pytest.raises(ValidationError) as error:
                self._save(department)
            [[message]] = error.value.messages.values()
            [other] = [name for name in others if f"or set `{name}` to" in message]
            others.remove(other)
            setattr(department, other, new)
        self._save(department)

        stored = self._load(department)
        assert [getattr(stored, name).name for name in names] == ["n2"] * 3
        assert _stored(Manager) == ["n2"]

    def test_child_whose_row_an_earlier_save_deleted_does_not_count_as_stored(self):
        department = self._department("head", "deputy")
        # Each field loaded its own object, and the save marks one of them deleted.
        loaded = (department.head, department.deputy)
        department.head = department.deputy = None
        self._save(department)
        [unmarked] = [child for child in loaded if not child.state_.is_destroyed]
        assert _stored(Manager) == []

        department.deputy = Manager(id=unmarked.id, name="n2")
        department.head = unmarked
        self._save(department)

        assert len(_stored(Manager)) == 1
        assert self._load(department).head.id == unmarked.id

    def test_new_object_beside_a_removed_child_of_another_class(self):
        department = Department(assistant=Assistant(name="a"))
        self._save(department)
        department = self._load(department)
        department.head = Manager(id=department.assistant.id, name="n2")
        department.assistant = None
        self._save(department)

        self._assert_stored(department, head="n2")
        assert _stored(Assistant) == []

    def test_child_of_another_class_with_the_identity_is_not_refused(self):
        department = Department(assistant=Assistant(name="a"))
        self._save(department)
        department = self._load(department)
        department.head = Manager(id=department.assistant.id, name="n2")
        self._save(department)

        self._assert_stored(department, head="n2")
        assert self._load(department).assistant.name == "a"

    @both_fields
    def test_stored_badge_given_to_the_new_object_stays_stored(self, assigned, other):
        department = self._department(other)
        manager = getattr(department, other)
        new = Manager(id=manager.id, name="n2", badges=[])
        setattr(department, assigned, new)
        new.badges.append(manager.badges[0])
        setattr(department, other, None)
        self._save(department)

        self._assert_stored(department, **{assigned: "n2"}, badges=["b1"])

    @both_fields
    def test_unchanged_badge_kept_in_the_new_object_is_stored(self, assigned, other):
        department = self._department(other)
        new = Manager(id=getattr(department, other).id, name="n2")
        setattr(department, assigned, new)
        new.badges = [new.badges[0]]
        setattr(department, other, None)
        self._save(department)

        self._assert_stored(department, **{assigned: "n2"}, badges=["b1"])

    @both_fields
    def test_new_object_with_another_identity_is_stored(self, assigned, other):
        department = self._department("head", "deputy")
        setattr(department, assigned, Manager(name="n2"))
        self._save(department)

        self._assert_stored(department, **{assigned: "n2", other: "m"}, badges=["b1"])

    @pytest.mark.parametrize("name", ["m", "edited"])
    def test_stored_child_in_both_fields_is_saved(self, name):
        department = self._department("head", "deputy")
        department.head.name = name
        department.deputy = department.head
        self._save(department)

        self._assert_stored(department, head=name, deputy=name, badges=["b1"])

    @both_fields
    def test_stored_child_moved_to_the_other_field_keeps_its_row(self, assigned, other):
        department = self._department(other)
        manager = getattr(department, other)
        setattr(department, assigned, manager)
        setattr(department, other, None)
        self._save(department)

        self._assert_stored(department, **{assigned: "m"}, badges=["b1"])
        assert getattr(self._load(department), assigned).id == manager.id

    @pytest.mark.parametrize("name", ["head", "deputy"])
    def test_stored_child_moved_to_a_list_keeps_its_row(self, name):
        department = self._department(name)
        manager = getattr(department, name)
        setattr(department, name, None)
        department.former.append(manager)
        self._save(department)

        stored = self._load(department)
        assert (stored.head, stored.deputy) == (None, None)
        assert [child.id for child in stored.former] == [manager.id]
        assert _stored(Badge) == ["b1"]


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestNewObjectInTwoFieldsOfAnEnclosedEntity:
    @pytest.fixture
    def company(self):
        """Load a stored company whose office holds clerk ``c`` in both fields."""
        office = Office(first=Clerk(name="c"))
        office.second = office.first
        company = Company(office=office)
        current_domain.repository_for(Company).add(company)
        return current_domain.repository_for(Company).get(company.id)

    @pytest.mark.parametrize(
        "assigned, other", [("first", "second"), ("second", "first")]
    )
    def test_save_refuses_it_in_one_field(self, company, assigned, other):
        # The clerk's id comes from its row, so the test loads neither field first.
        [clerk] = current_domain.repository_for(Clerk)._dao.query.all().items
        setattr(company.office, assigned, Clerk(id=clerk.id, name="n2"))

        repo = current_domain.repository_for(Company)
        with pytest.raises(ValidationError) as error:
            repo.add(company)
        [message] = error.value.messages[assigned]
        assert f"`{assigned}`" in message and f"`{other}`" in message

        office = repo.get(company.id).office
        assert (office.first.name, office.second.name) == ("c", "c")

    @pytest.mark.parametrize(
        "assigned, other", [("first", "second"), ("second", "first")]
    )
    def test_new_parent_with_the_stored_identity_drops_the_other_field(
        self, company, assigned, other
    ):
        office_id, clerk_id = company.office.id, company.office.first.id
        company.office = Office(id=office_id, name="o2")
        setattr(company.office, assigned, Clerk(id=clerk_id, name="n2"))
        repo = current_domain.repository_for(Company)
        repo.add(company)

        office = repo.get(company.id).office
        assert (office.name, getattr(office, assigned).name) == ("o2", "n2")
        assert getattr(office, other) is None
        assert _stored(Clerk) == ["n2"]

    @pytest.mark.parametrize("assigned, other", [("main", "spare"), ("spare", "main")])
    def test_loaded_child_that_the_save_drops_is_not_checked(self, assigned, other):
        key = Key(name="k")
        company = Company(office=Office(first=Clerk(main=key, spare=key)))
        repo = current_domain.repository_for(Company)
        repo.add(company)
        company = repo.get(company.id)
        company.office = Office(id=company.office.id, name="o2")
        # The read loads the clerk of the stored office, which the save deletes.
        setattr(company.office.first, assigned, Key(id=key.id, name="k2"))
        repo.add(company)

        office = repo.get(company.id).office
        assert (office.name, office.first) == ("o2", None)
        assert (_stored(Clerk), _stored(Key)) == ([], [])

    @pytest.mark.parametrize("assigned, other", [("main", "spare"), ("spare", "main")])
    def test_loaded_child_dropped_from_a_list_replacement_is_not_checked(
        self, assigned, other
    ):
        key = Key(name="k")
        company = Company(branches=[Office(first=Clerk(main=key, spare=key))])
        repo = current_domain.repository_for(Company)
        repo.add(company)
        company = repo.get(company.id)
        [stored] = company.branches
        company.branches.remove(stored)
        branch = Office(id=stored.id, name="o2")
        company.branches.append(branch)
        # The read loads the clerk of the stored branch, which the save deletes.
        setattr(branch.first, assigned, Key(id=key.id, name="k2"))
        repo.add(company)

        assert branch.first is None
        [branch] = repo.get(company.id).branches
        assert (branch.name, branch.first) == ("o2", None)
        assert (_stored(Clerk), _stored(Key)) == ([], [])

    @pytest.mark.parametrize("assigned, other", [("main", "spare"), ("spare", "main")])
    def test_save_refuses_it_in_a_stored_child_given_to_a_new_parent(
        self, assigned, other
    ):
        key = Key(name="k")
        company = Company(office=Office(first=Clerk(main=key, spare=key)))
        repo = current_domain.repository_for(Company)
        repo.add(company)
        company = repo.get(company.id)
        clerk = company.office.first
        company.office = Office(id=company.office.id, name="o2")
        company.office.first = clerk
        setattr(clerk, assigned, Key(id=key.id, name="k2"))

        with pytest.raises(ValidationError) as error:
            repo.add(company)
        [message] = error.value.messages[assigned]
        assert f"`{other}`" in message
        assert (_stored(Office), _stored(Key)) == (["o"], ["k"])

    @pytest.mark.parametrize(
        "assigned, other", [("first", "second"), ("second", "first")]
    )
    def test_save_refuses_it_in_a_new_parent(self, company, assigned, other):
        clerk = company.office.first
        company.office = Office(name="o2")
        setattr(company.office, other, clerk)
        setattr(company.office, assigned, Clerk(id=clerk.id, name="n2"))

        repo = current_domain.repository_for(Company)
        with pytest.raises(ValidationError) as error:
            repo.add(company)
        [message] = error.value.messages[assigned]
        assert f"`{assigned}`" in message and f"`{other}`" in message
        assert (_stored(Office), _stored(Clerk)) == (["o"], ["c"])

    @pytest.mark.parametrize(
        "assigned, other", [("first", "second"), ("second", "first")]
    )
    def test_save_refuses_it_in_an_entity_of_a_list(self, assigned, other):
        clerk = Clerk(name="c")
        company = Company(branches=[Office(first=clerk, second=clerk)])
        repo = current_domain.repository_for(Company)
        repo.add(company)
        company = repo.get(company.id)
        [branch] = company.branches
        setattr(branch, assigned, Clerk(id=clerk.id, name="n2"))

        with pytest.raises(ValidationError) as error:
            repo.add(company)
        [message] = error.value.messages[assigned]
        assert f"`{other}`" in message
        assert _stored(Clerk) == ["c"]

    @pytest.mark.parametrize("assigned, other", [("main", "spare"), ("spare", "main")])
    def test_save_refuses_it_three_levels_down(self, assigned, other):
        key = Key(name="k")
        company = Company(office=Office(first=Clerk(main=key, spare=key)))
        repo = current_domain.repository_for(Company)
        repo.add(company)
        company = repo.get(company.id)
        setattr(company.office.first, assigned, Key(id=key.id, name="k2"))

        with pytest.raises(ValidationError) as error:
            repo.add(company)
        [message] = error.value.messages[assigned]
        assert f"`{other}`" in message
        assert _stored(Key) == ["k"]

    @pytest.mark.parametrize(
        "assigned, other", [("first", "second"), ("second", "first")]
    )
    @pytest.mark.parametrize("source, target", [(0, 1), (1, 0)])
    @pytest.mark.parametrize("kept_in", ["first", "second"])
    def test_child_moved_to_a_sibling_is_not_replaced(
        self, assigned, other, source, target, kept_in
    ):
        company = Company(branches=[Office(name="o1"), Office(name="o2")])
        setattr(company.branches[source], other, Clerk(name="c"))
        repo = current_domain.repository_for(Company)
        repo.add(company)
        company = repo.get(company.id)
        # A database can return the list in any order.
        branches = sorted(company.branches, key=lambda office: office.name)
        old, sibling = branches[source], branches[target]
        clerk = getattr(old, other)
        setattr(old, other, None)
        setattr(sibling, kept_in, clerk)
        setattr(old, assigned, Clerk(id=clerk.id, name="n2"))

        with pytest.raises(ValidationError, match="already present"):
            repo.add(company)
        assert _stored(Clerk) == ["c"]

    @pytest.mark.parametrize("assigned, other", [("main", "spare"), ("spare", "main")])
    @pytest.mark.parametrize("remedy", ["share", "clear"])
    def test_save_refuses_an_object_of_a_subclass(self, assigned, other, remedy):
        company = Company(office=Office(first=Clerk(**{other: Key(name="k")})))
        repo = current_domain.repository_for(Company)
        repo.add(company)
        company = repo.get(company.id)
        clerk = company.office.first
        new = MasterKey(id=getattr(clerk, other).id, name="k2")
        setattr(clerk, assigned, new)

        with pytest.raises(ValidationError) as error:
            repo.add(company)
        [message] = error.value.messages[assigned]
        assert "a new MasterKey with the identity of the stored Key" in message
        assert _stored(Key) == ["k"]

        setattr(clerk, other, new if remedy == "share" else None)
        repo.add(company)
        assert _stored(Key) == ["k2"]

    @pytest.mark.parametrize(
        "giver, receiver", [("first", "second"), ("second", "first")]
    )
    @pytest.mark.parametrize("receiver_is_stored", [True, False])
    @pytest.mark.parametrize("slot", ["main", "spare"])
    def test_new_object_takes_the_key_that_a_new_sibling_loaded(
        self, giver, receiver, receiver_is_stored, slot
    ):
        clerks = {name: Clerk(**{slot: Key(name=name)}) for name in (giver, receiver)}
        company = Company(office=Office(**clerks))
        repo = current_domain.repository_for(Company)
        repo.add(company)
        company = repo.get(company.id)
        office = company.office
        # The giver takes the identity of the receiver's stored clerk, so a read of its
        # slot loads that clerk's key. The save deletes the key's row.
        new_giver = Clerk(id=getattr(office, receiver).id, name="n1")
        taken = {"id": getattr(office, giver).id} if receiver_is_stored else {}
        new_receiver = Clerk(**taken, name="n2")
        setattr(office, giver, new_giver)
        setattr(office, receiver, new_receiver)
        key = getattr(new_giver, slot)
        setattr(new_giver, slot, None)
        setattr(new_receiver, slot, key)
        repo.add(company)

        office = repo.get(company.id).office
        assert getattr(getattr(office, giver), slot) is None
        assert getattr(getattr(office, receiver), slot).id == key.id
        assert _stored(Key) == [receiver]
