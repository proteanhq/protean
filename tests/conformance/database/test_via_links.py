"""A child that names its foreign key with ``via`` stores and reads that one link (#2863)."""

import pytest

from protean import Aggregate, Entity
from protean.fields import HasMany, String
from protean.port.database import DatabaseCapabilities


class Writer(Aggregate):
    name: String(max_length=50)
    posts = HasMany("Post", via="writer_uuid")


class Post(Entity, part_of=Writer):
    title: String(max_length=100)
    writer_uuid: String(max_length=50)


class Author(Aggregate):
    name: String(max_length=50)
    posts_default = HasMany("BlogPost")
    posts_custom = HasMany("BlogPost", via="author_uuid")


class BlogPost(Entity, part_of=Author):
    title: String(max_length=100)
    author_id: String(max_length=50)
    author_uuid: String(max_length=50)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    for element in (Writer, Post, Author, BlogPost):
        test_domain.register(element)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_a_new_identifier_on_a_loaded_child_resolves_the_new_parent(db, test_domain):
    repo = test_domain.repository_for(Writer)
    first = Writer(name="a1", posts=[Post(title="p")])
    second = Writer(name="a2")
    repo.add(first)
    repo.add(second)
    loaded = repo.get(first.id)
    post = loaded.posts[0]
    assert post.writer is loaded

    post.writer_uuid = second.id

    assert post.writer.id == second.id
    assert post.writer.name == "a2"


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_a_shared_child_loads_in_the_field_that_added_it(db, test_domain):
    repo = test_domain.repository_for(Author)
    author = Author(
        name="a",
        posts_default=[BlogPost(title="default")],
        posts_custom=[BlogPost(title="custom")],
    )
    repo.add(author)

    loaded = repo.get(author.id)

    assert [post.title for post in loaded.posts_default] == ["default"]
    assert [post.title for post in loaded.posts_custom] == ["custom"]
    assert loaded.posts_default[0].author_uuid is None
    assert loaded.posts_custom[0].author_id is None


@pytest.mark.requires(DatabaseCapabilities.CRUD)
def test_a_child_moved_between_two_fields_loads_in_the_new_one(db, test_domain):
    repo = test_domain.repository_for(Author)
    author = Author(name="a", posts_default=[BlogPost(title="p")])
    repo.add(author)
    loaded = repo.get(author.id)
    post = loaded.posts_default[0]

    loaded.posts_default.remove(post)
    loaded.posts_custom.append(post)
    repo.add(loaded)

    moved = repo.get(author.id)
    assert moved.posts_default == []
    assert [post.title for post in moved.posts_custom] == ["p"]
