from datetime import UTC, datetime

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.fields import DateTime, HasMany, HasOne, Reference, String, Text
from protean.port.database import DatabaseCapabilities


class Comment(BaseEntity):
    content: Text()
    added_on: DateTime()

    post = Reference("Post")


class Post(BaseAggregate):
    title: String(max_length=255, required=True)
    body: Text()
    comments = HasMany(Comment)


class Cover(BaseEntity):
    image: String(max_length=255, required=True)

    album = Reference("Album")


class Album(BaseAggregate):
    name: String(max_length=255, required=True)
    cover = HasOne(Cover)


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(Comment, part_of=Post)
    test_domain.register(Album)
    test_domain.register(Cover, part_of=Album)
    test_domain.init(traverse=False)


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestHasManyPersistence:
    def test_persist_aggregate_with_child_entities(self, test_domain):
        post = Post(title="Hello World", body="First post")
        post.add_comments(Comment(content="Great post!", added_on=datetime.now(UTC)))
        post.add_comments(Comment(content="Thanks!", added_on=datetime.now(UTC)))
        test_domain.repository_for(Post).add(post)

        retrieved = test_domain.repository_for(Post).get(post.id)
        assert retrieved.title == "Hello World"
        assert len(retrieved.comments) == 2

        comment_contents = {c.content for c in retrieved.comments}
        assert comment_contents == {"Great post!", "Thanks!"}

    def test_persist_aggregate_with_no_children(self, test_domain):
        post = Post(title="Empty Post", body="No comments yet")
        test_domain.repository_for(Post).add(post)

        retrieved = test_domain.repository_for(Post).get(post.id)
        assert retrieved.title == "Empty Post"
        assert len(retrieved.comments) == 0

    def test_child_entity_attributes_round_trip(self, test_domain):
        now = datetime.now(UTC)
        post = Post(title="Detailed Post", body="With timestamps")
        post.add_comments(Comment(content="Timed comment", added_on=now))
        test_domain.repository_for(Post).add(post)

        retrieved = test_domain.repository_for(Post).get(post.id)
        comment = retrieved.comments[0]
        assert comment.content == "Timed comment"
        assert comment.added_on is not None


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestHasManyUpdate:
    def test_add_child_to_existing_aggregate(self, test_domain):
        post = Post(title="Growing Post", body="Will get comments")
        test_domain.repository_for(Post).add(post)

        retrieved = test_domain.repository_for(Post).get(post.id)
        retrieved.add_comments(
            Comment(content="Late comment", added_on=datetime.now(UTC))
        )
        test_domain.repository_for(Post).add(retrieved)

        updated = test_domain.repository_for(Post).get(post.id)
        assert len(updated.comments) == 1
        assert updated.comments[0].content == "Late comment"

    def test_add_multiple_children_incrementally(self, test_domain):
        post = Post(title="Incremental Post", body="Step by step")
        post.add_comments(Comment(content="First", added_on=datetime.now(UTC)))
        test_domain.repository_for(Post).add(post)

        retrieved = test_domain.repository_for(Post).get(post.id)
        retrieved.add_comments(Comment(content="Second", added_on=datetime.now(UTC)))
        test_domain.repository_for(Post).add(retrieved)

        updated = test_domain.repository_for(Post).get(post.id)
        assert len(updated.comments) == 2

    def test_update_existing_child_attributes(self, test_domain):
        post = Post(title="Editable Post", body="With editable comments")
        post.add_comments(Comment(content="Original", added_on=datetime.now(UTC)))
        test_domain.repository_for(Post).add(post)

        retrieved = test_domain.repository_for(Post).get(post.id)
        comment = retrieved.comments[0]
        comment.content = "Edited"
        retrieved.add_comments(comment)
        test_domain.repository_for(Post).add(retrieved)

        updated = test_domain.repository_for(Post).get(post.id)
        assert len(updated.comments) == 1
        assert updated.comments[0].content == "Edited"


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestHasManyRemoval:
    def test_remove_single_child(self, test_domain):
        post = Post(title="Shrinking Post", body="Will lose a comment")
        comment = Comment(content="Doomed comment", added_on=datetime.now(UTC))
        post.add_comments(comment)
        test_domain.repository_for(Post).add(post)

        retrieved = test_domain.repository_for(Post).get(post.id)
        retrieved.remove_comments(retrieved.comments[0])
        test_domain.repository_for(Post).add(retrieved)

        updated = test_domain.repository_for(Post).get(post.id)
        assert len(updated.comments) == 0

    def test_remove_one_child_from_many(self, test_domain):
        post = Post(title="Selective Post", body="Remove one of two")
        comment1 = Comment(content="Keep me", added_on=datetime.now(UTC))
        comment2 = Comment(content="Remove me", added_on=datetime.now(UTC))
        post.add_comments(comment1)
        post.add_comments(comment2)
        test_domain.repository_for(Post).add(post)

        retrieved = test_domain.repository_for(Post).get(post.id)
        to_remove = next(c for c in retrieved.comments if c.content == "Remove me")
        retrieved.remove_comments(to_remove)
        test_domain.repository_for(Post).add(retrieved)

        updated = test_domain.repository_for(Post).get(post.id)
        assert len(updated.comments) == 1
        assert updated.comments[0].content == "Keep me"


@pytest.mark.requires(DatabaseCapabilities.CRUD)
class TestUnsavedChildChanges:
    """Change a child twice between saves, then save."""

    def test_replacing_an_unsaved_has_one_child_stores_only_the_second(
        self, test_domain
    ):
        album = Album(name="First", cover=Cover(image="i.png"))
        album.cover = Cover(image="j.png")
        test_domain.repository_for(Album).add(album)

        retrieved = test_domain.repository_for(Album).get(album.id)
        assert retrieved.cover.image == "j.png"

    def test_replacing_a_stored_has_one_child_twice_stores_only_the_last(
        self, test_domain
    ):
        album_repo = test_domain.repository_for(Album)
        album = Album(name="First", cover=Cover(image="a.png"))
        album_repo.add(album)

        retrieved = album_repo.get(album.id)
        first_id = retrieved.cover.id
        retrieved.cover = Cover(image="b.png")
        retrieved.cover = Cover(image="c.png")
        album_repo.add(retrieved)

        updated = album_repo.get(album.id)
        assert updated.cover.image == "c.png"
        assert updated.cover.id != first_id

    def test_removing_an_unsaved_has_many_child_stores_no_comment(self, test_domain):
        comment = Comment(content="Removed", added_on=datetime.now(UTC))
        post = Post(title="Post", body="Body", comments=[comment])
        post.remove_comments(comment)
        test_domain.repository_for(Post).add(post)

        retrieved = test_domain.repository_for(Post).get(post.id)
        assert retrieved.comments == []
