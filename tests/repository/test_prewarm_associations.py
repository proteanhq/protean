"""``get()``, ``get_or_none()`` and ``find_by()`` fill every ``HasMany`` and ``HasOne`` field cache.

A loaded aggregate then holds its whole aggregate boundary, with no lazy load.
"""

from uuid import uuid4

import pytest
from pydantic import Field

from protean.core.aggregate import BaseAggregate

from .child_entities import Comment, Post, PostMeta


class Person(BaseAggregate):
    id: str = Field(
        json_schema_extra={"identifier": True},
        default_factory=lambda: str(uuid4()),
    )
    name: str


@pytest.fixture(autouse=True)
def register_elements(test_domain):
    test_domain.register(Post)
    test_domain.register(PostMeta, part_of=Post)
    test_domain.register(Comment, part_of=Post)
    test_domain.register(Person)
    test_domain.init(traverse=False)


@pytest.fixture()
def persisted_post_with_children(test_domain):
    post = Post(
        title="Test Post",
        slug="test-post",
        content="Hello World",
    )
    post.post_meta = PostMeta(likes=42)
    post.comments = [
        Comment(content="First comment"),
        Comment(content="Second comment"),
    ]
    test_domain.repository_for(Post).add(post)
    return post


@pytest.fixture()
def persisted_post_without_children(test_domain):
    post = Post(
        title="Bare Post",
        slug="bare-post",
        content="No children here",
    )
    test_domain.repository_for(Post).add(post)
    return post


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestPrewarmOnGet:
    def test_has_many_prewarmed_after_get(
        self, test_domain, persisted_post_with_children
    ):
        post = test_domain.repository_for(Post).get(persisted_post_with_children.id)

        comments_field = Post.__dict__["comments"]
        assert comments_field.is_cached(post)

        assert len(post.comments) == 2
        contents = {c.content for c in post.comments}
        assert contents == {"First comment", "Second comment"}

    def test_has_one_prewarmed_after_get(
        self, test_domain, persisted_post_with_children
    ):
        post = test_domain.repository_for(Post).get(persisted_post_with_children.id)

        post_meta_field = Post.__dict__["post_meta"]
        assert post_meta_field.is_cached(post)

        assert post.post_meta is not None
        assert post.post_meta.likes == 42

    def test_both_associations_prewarmed(
        self, test_domain, persisted_post_with_children
    ):
        post = test_domain.repository_for(Post).get(persisted_post_with_children.id)

        comments_field = Post.__dict__["comments"]
        post_meta_field = Post.__dict__["post_meta"]

        assert comments_field.is_cached(post)
        assert post_meta_field.is_cached(post)

    def test_aggregate_without_associations_works(self, test_domain):
        person = Person(name="Alice")
        test_domain.repository_for(Person).add(person)

        retrieved = test_domain.repository_for(Person).get(person.id)
        assert retrieved.name == "Alice"

    def test_prewarmed_has_many_children_not_marked_changed(
        self, test_domain, persisted_post_with_children
    ):
        post = test_domain.repository_for(Post).get(persisted_post_with_children.id)

        for comment in post.comments:
            assert not comment.state_.is_changed
            assert comment.state_.is_persisted

    def test_no_children_still_caches_empty(
        self, test_domain, persisted_post_without_children
    ):
        post = test_domain.repository_for(Post).get(persisted_post_without_children.id)

        comments_field = Post.__dict__["comments"]
        post_meta_field = Post.__dict__["post_meta"]

        assert comments_field.is_cached(post)
        assert post_meta_field.is_cached(post)

        assert post.comments == []
        assert post.post_meta is None

    def test_children_data_matches_persisted(
        self, test_domain, persisted_post_with_children
    ):
        post = test_domain.repository_for(Post).get(persisted_post_with_children.id)

        assert len(post.comments) == 2
        comment_contents = sorted(c.content for c in post.comments)
        assert comment_contents == ["First comment", "Second comment"]

        assert post.post_meta.likes == 42

    def test_has_many_and_has_one_prewarmed_after_get_or_none(
        self, test_domain, persisted_post_with_children
    ):
        post = test_domain.repository_for(Post).get_or_none(
            persisted_post_with_children.id
        )

        assert post is not None

        comments_field = Post.__dict__["comments"]
        post_meta_field = Post.__dict__["post_meta"]

        assert comments_field.is_cached(post)
        assert post_meta_field.is_cached(post)

        assert len(post.comments) == 2
        assert post.post_meta is not None
        assert post.post_meta.likes == 42

    def test_get_or_none_returns_none_on_miss(self, test_domain):
        post = test_domain.repository_for(Post).get_or_none("nonexistent-id")
        assert post is None


@pytest.mark.database
@pytest.mark.usefixtures("db")
class TestPrewarmOnFindBy:
    def test_find_by_prewarms_associations(
        self, test_domain, persisted_post_with_children
    ):
        post = test_domain.repository_for(Post).find_by(slug="test-post")

        comments_field = Post.__dict__["comments"]
        post_meta_field = Post.__dict__["post_meta"]

        assert comments_field.is_cached(post)
        assert post_meta_field.is_cached(post)

        assert len(post.comments) == 2
        assert post.post_meta is not None
        assert post.post_meta.likes == 42

    def test_find_by_no_children(self, test_domain, persisted_post_without_children):
        post = test_domain.repository_for(Post).find_by(slug="bare-post")

        comments_field = Post.__dict__["comments"]
        assert comments_field.is_cached(post)
        assert post.comments == []
