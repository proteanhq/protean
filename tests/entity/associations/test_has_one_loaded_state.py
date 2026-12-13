"""A ``HasOne`` child loaded with its aggregate is unchanged (#2588)."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.fields import HasOne, List, String
from protean.infra.dao import DAO


class Post(BaseAggregate):
    title = String(required=True)
    summary = HasOne("Summary")


class Summary(BaseEntity):
    text = String(required=True)
    tags = List(content_type=String)
    note = HasOne("Note")


class Note(BaseEntity):
    body = String(required=True)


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
    test_domain.register(Book)
    test_domain.register(Cover, part_of=Book)
    test_domain.init(traverse=False)


@pytest.fixture
def stored_post(test_domain):
    post = Post(title="t", summary=Summary(text="s", tags=["a"], note=Note(body="n")))
    test_domain.repository_for(Post).add(post)
    return post


@pytest.fixture
def stored_book(test_domain):
    book = Book(title="t", cover=Cover(colour="red"))
    test_domain.repository_for(Book).add(book)
    return book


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
