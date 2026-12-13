"""A ``HasOne`` child loaded with its aggregate is unchanged (#2588)."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.exceptions import ExpectedVersionError
from protean.fields import Dict, HasMany, HasOne, List, String
from protean.infra.dao import DAO


class Post(BaseAggregate):
    title = String(required=True)
    summary = HasOne("Summary")
    comments = HasMany("Comment")


class Summary(BaseEntity):
    text = String(required=True)
    tags = List(content_type=String)
    prefs = Dict()
    note = HasOne("Note")


class Note(BaseEntity):
    body = String(required=True)


class Comment(BaseEntity):
    body = String(required=True)


class Shelf(BaseAggregate):
    name = String(required=True)
    slots = HasMany("Slot")


class Slot(BaseEntity):
    position = String(required=True)
    label = HasOne("Label")


class Label(BaseEntity):
    text = String(required=True)


class Book(BaseAggregate):
    title = String(required=True)
    cover = HasOne("Cover", via="book_ref")


class Cover(BaseEntity):
    colour = String(required=True)
    book_ref = String()


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(Summary, part_of=Post)
    test_domain.register(Note, part_of=Summary)
    test_domain.register(Comment, part_of=Post)
    test_domain.register(Book)
    test_domain.register(Cover, part_of=Book)
    test_domain.register(Shelf)
    test_domain.register(Slot, part_of=Shelf)
    test_domain.register(Label, part_of=Slot)
    test_domain.init(traverse=False)


@pytest.fixture
def stored_post(test_domain):
    post = Post(
        title="t",
        summary=Summary(text="s", tags=["a"], prefs={"k": 1}, note=Note(body="n")),
    )
    test_domain.repository_for(Post).add(post)
    return post


@pytest.fixture
def stored_book(test_domain):
    book = Book(title="t", cover=Cover(colour="red"))
    test_domain.repository_for(Book).add(book)
    return book


@pytest.fixture
def stored_shelf(test_domain):
    shelf = Shelf(name="s", slots=[Slot(position="1", label=Label(text="l"))])
    test_domain.repository_for(Shelf).add(shelf)
    return shelf


@pytest.fixture
def saved_classes(monkeypatch):
    """Record the class of each entity a DAO saves."""
    saved = []
    original_save = DAO.save

    def save(self, entity_obj, **kwargs):
        saved.append(type(entity_obj))
        return original_save(self, entity_obj, **kwargs)

    monkeypatch.setattr(DAO, "save", save)
    return saved


def test_a_loaded_summary_is_unchanged(test_domain, stored_post):
    loaded = test_domain.repository_for(Post).get(stored_post.id)

    assert loaded.summary is not None
    assert loaded.summary.state_.is_changed is False
    assert loaded.summary.post_id == stored_post.id


def test_a_loaded_grandchild_is_unchanged(test_domain, stored_post):
    loaded = test_domain.repository_for(Post).get(stored_post.id)

    assert loaded.summary.note is not None
    assert loaded.summary.note.state_.is_changed is False


def test_a_child_loaded_through_via_is_unchanged(test_domain, stored_book):
    loaded = test_domain.repository_for(Book).get(stored_book.id)

    assert loaded.cover is not None
    assert loaded.cover.state_.is_changed is False
    assert loaded.cover.book_ref == stored_book.id


def test_a_label_loaded_under_a_slot_is_unchanged(test_domain, stored_shelf):
    loaded = test_domain.repository_for(Shelf).get(stored_shelf.id)

    assert len(loaded.slots) == 1
    label = loaded.slots[0].label
    assert label is not None
    assert label.state_.is_changed is False
    assert label.slot_id == loaded.slots[0].id


def test_saving_a_loaded_shelf_with_no_change_writes_nothing(
    test_domain, stored_shelf, saved_classes
):
    repo = test_domain.repository_for(Shelf)
    loaded = repo.get(stored_shelf.id)
    assert loaded.slots[0].label is not None

    repo.add(loaded)

    assert saved_classes == []
    assert repo.get(stored_shelf.id)._version == 0


def test_saving_a_loaded_post_with_no_change_keeps_the_version(
    test_domain, stored_post, saved_classes
):
    repo = test_domain.repository_for(Post)
    loaded = repo.get(stored_post.id)
    assert loaded.summary.note is not None

    repo.add(loaded)

    assert saved_classes == []
    assert repo.get(stored_post.id)._version == 0


def test_saving_a_loaded_book_with_no_change_writes_nothing(
    test_domain, stored_book, saved_classes
):
    repo = test_domain.repository_for(Book)
    loaded = repo.get(stored_book.id)
    assert loaded.cover is not None

    repo.add(loaded)

    assert saved_classes == []
    assert repo.get(stored_book.id)._version == 0


def test_an_edit_to_the_loaded_summary_is_stored_and_advances_the_version(
    test_domain, stored_post
):
    repo = test_domain.repository_for(Post)
    loaded = repo.get(stored_post.id)
    loaded.summary.text = "new"

    repo.add(loaded)

    reloaded = repo.get(stored_post.id)
    assert reloaded.summary.text == "new"
    assert reloaded._version == 1


def test_saving_a_loaded_post_with_no_summary_keeps_the_version(test_domain):
    repo = test_domain.repository_for(Post)
    post = Post(title="t")
    repo.add(post)
    loaded = repo.get(post.id)

    assert loaded.summary is None

    repo.add(loaded)

    assert repo.get(post.id)._version == 0


def test_an_in_place_append_to_a_loaded_summary_is_not_stored(test_domain, stored_post):
    # TODO(#2637): invert this test once in-place changes are tracked.
    repo = test_domain.repository_for(Post)
    loaded = repo.get(stored_post.id)
    loaded.summary.tags.append("b")

    repo.add(loaded)

    reloaded = repo.get(stored_post.id)
    assert reloaded.summary.tags == ["a"]
    assert reloaded._version == 0


def test_an_in_place_change_to_a_loaded_summary_dict_is_not_stored(
    test_domain, stored_post
):
    # TODO(#2637): invert this test once in-place changes are tracked.
    repo = test_domain.repository_for(Post)
    loaded = repo.get(stored_post.id)
    loaded.summary.prefs["z"] = 2

    repo.add(loaded)

    reloaded = repo.get(stored_post.id)
    assert reloaded.summary.prefs == {"k": 1}
    assert reloaded._version == 0


def test_an_in_place_append_is_stored_when_a_summary_field_is_assigned(
    test_domain, stored_post
):
    repo = test_domain.repository_for(Post)
    loaded = repo.get(stored_post.id)
    loaded.summary.tags.append("b")
    loaded.summary.text = "new"

    repo.add(loaded)

    reloaded = repo.get(stored_post.id)
    assert reloaded.summary.text == "new"
    assert reloaded.summary.tags == ["a", "b"]


def test_two_copies_that_each_add_a_comment_both_save(test_domain, stored_post):
    repo = test_domain.repository_for(Post)
    first = repo.get(stored_post.id)
    second = repo.get(stored_post.id)
    first.add_comments(Comment(body="a"))
    second.add_comments(Comment(body="b"))

    repo.add(first)
    repo.add(second)

    reloaded = repo.get(stored_post.id)
    assert sorted(comment.body for comment in reloaded.comments) == ["a", "b"]
    assert reloaded._version == 0


def test_two_copies_that_add_a_comment_and_change_the_title_conflict(
    test_domain, stored_post
):
    repo = test_domain.repository_for(Post)
    first = repo.get(stored_post.id)
    second = repo.get(stored_post.id)
    first.add_comments(Comment(body="a"))
    first.title = "first"
    second.add_comments(Comment(body="b"))
    second.title = "second"

    repo.add(first)
    with pytest.raises(ExpectedVersionError):
        repo.add(second)
