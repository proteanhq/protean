import pytest

from protean import Aggregate, Entity, UnitOfWork
from protean.fields import HasMany, HasOne, String
from protean.utils.globals import current_domain

from .child_entities import Comment, Post, PostMeta

_MODULE = "tests.repository.test_has_one_state_tracking"


class Order(Aggregate):
    name: String(default="o")
    note = HasOne(f"{_MODULE}.Note")


class Note(Entity, part_of=Order):
    text: String(default="n")
    tags = HasMany(f"{_MODULE}.Tag")
    stamp = HasOne(f"{_MODULE}.Stamp")


class Tag(Entity, part_of=Note):
    name: String(default="t")


class Stamp(Entity, part_of=Note):
    name: String(default="s")
    seals = HasMany(f"{_MODULE}.Seal")


class Seal(Entity, part_of=Stamp):
    name: String(default="w")


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(PostMeta)
    test_domain.register(Comment)
    for element in (Order, Note, Tag, Stamp, Seal):
        test_domain.register(element)
    test_domain.init(traverse=False)


def _save(order):
    current_domain.repository_for(Order).add(order)


def _load(order):
    return current_domain.repository_for(Order).get(order.id)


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

        # The HasOne field records an "UPDATED" change when the test assigns the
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
        order.note.add_tags(Tag(name="t2"))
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
        order.note = _load(order).note
        _save(order)

        _assert_stored(order, text="n1", tags=["t1"], stamp="s1", seals=["w1"])

    @both_ways_to_assign
    @pytest.mark.parametrize("edited", [False, True])
    def test_outdated_copy_of_the_stored_child_leaves_the_enclosed_rows(
        self, order, assign, edited
    ):
        copy = _load(order).note
        assert [tag.name for tag in copy.tags] == ["t1"]
        order.note.remove_tags(order.note.tags[0])
        order.note.add_tags(Tag(name="t2"))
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
        copy = _load(order).note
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
        source = _load(order).note if from_copy else order.note
        order.note = Note(
            id=source.id, text="n2", tags=list(source.tags), stamp=source.stamp
        )
        _save(order)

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
