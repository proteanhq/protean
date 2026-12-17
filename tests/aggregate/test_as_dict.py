from datetime import UTC, datetime

from protean import Aggregate, Entity, ValueObject
from protean.fields import DateTime, HasMany, HasOne, Integer, Reference, String, Text
from protean.fields import ValueObject as ValueObjectField
from protean.utils import _utcnow_func


class TestAggregateWithNoEnclosedEntitiesOrValueObjects:
    def test_basic_as_dict(self, test_domain):
        class Post(Aggregate):
            title: String(required=True, max_length=1000)
            slug: String(required=True, max_length=1024)
            content: Text(required=True)

        test_domain.register(Post)
        test_domain.init(traverse=False)

        post = Post(title="Test Post", slug="test-post", content="Do Re Mi Fa")

        assert post.to_dict() == {
            "id": post.id,
            "title": "Test Post",
            "slug": "test-post",
            "content": "Do Re Mi Fa",
            "_version": -1,
        }

    def test_as_dict_with_date_fields(self, test_domain):
        class Post(Aggregate):
            title: String(required=True, max_length=1000)
            slug: String(required=True, max_length=1024)
            content: Text(required=True)
            posted_at: DateTime(default=_utcnow_func)

        test_domain.register(Post)
        test_domain.init(traverse=False)

        current_time = datetime.now(UTC)
        post = Post(
            title="Test Post",
            slug="test-post",
            content="Do Re Mi Fa",
            posted_at=current_time,
        )

        assert post.to_dict() == {
            "id": post.id,
            "title": "Test Post",
            "slug": "test-post",
            "content": "Do Re Mi Fa",
            "posted_at": current_time.isoformat(),
            "_version": -1,
        }

    def test_as_dict_with_aggregate_that_has_many_entities(self, test_domain):
        class Comment(Entity):
            content: Text(required=True)

            post = Reference("Post")

        class Post(Aggregate):
            title: String(required=True, max_length=1000)
            slug: String(required=True, max_length=1024)
            content: Text(required=True)

            comments = HasMany(Comment)

        test_domain.register(Post)
        test_domain.register(Comment, part_of=Post)
        test_domain.init(traverse=False)

        post = Post(title="Test Post", slug="test-post", content="Do Re Mi Fa")
        comment1 = Comment(content="first comment")
        comment2 = Comment(content="second comment")
        post.add_comments([comment1, comment2])

        assert post.to_dict() == {
            "id": post.id,
            "title": "Test Post",
            "slug": "test-post",
            "content": "Do Re Mi Fa",
            "comments": [
                {"id": comment1.id, "content": "first comment"},
                {"id": comment2.id, "content": "second comment"},
            ],
            "_version": -1,
        }

    def test_as_dict_with_aggregate_that_has_many_entities_with_reference(
        self, test_domain
    ):
        class Comment(Entity):
            content: Text(required=True)
            post = Reference("Post")

        class Post(Aggregate):
            title: String(required=True, max_length=1000)
            slug: String(required=True, max_length=1024)
            content: Text(required=True)

            comments = HasMany(Comment)

        test_domain.register(Post)
        test_domain.register(Comment, part_of=Post)
        test_domain.init(traverse=False)

        post = Post(title="Test Post", slug="test-post", content="Do Re Mi Fa")
        comment1 = Comment(content="first comment", post=post)
        comment2 = Comment(content="second comment", post=post)
        post.add_comments([comment1, comment2])

        assert post.to_dict() == {
            "id": post.id,
            "title": "Test Post",
            "slug": "test-post",
            "content": "Do Re Mi Fa",
            "comments": [
                {"id": comment1.id, "content": "first comment"},
                {"id": comment2.id, "content": "second comment"},
            ],
            "_version": -1,
        }

    def test_as_dict_with_aggregate_that_has_one_entity(self, test_domain):
        class Post(Aggregate):
            title: String(required=True, max_length=1000)
            slug: String(required=True, max_length=1024)
            content: Text(required=True)

            meta = HasOne("PostMeta")

        class PostMeta(Entity, part_of=Post):
            likes: Integer(default=0)

        test_domain.register(Post)
        test_domain.register(PostMeta)
        test_domain.init(traverse=False)

        meta = PostMeta(likes=27)
        post = Post(
            title="Test Post", slug="test-post", content="Do Re Mi Fa", meta=meta
        )

        assert post.to_dict() == {
            "id": post.id,
            "title": "Test Post",
            "slug": "test-post",
            "content": "Do Re Mi Fa",
            "meta": {"id": meta.id, "likes": 27},
            "_version": -1,
        }

    def test_as_dict_with_aggregate_that_has_a_value_object(self, test_domain):
        class Email(ValueObject):
            address: String(max_length=254, required=True)

        class User(Aggregate):
            email = ValueObjectField(Email, required=True)
            password: String(required=True, max_length=255)

        test_domain.register(User)
        test_domain.init(traverse=False)

        user = User(email=Email(address="john.doe@gmail.com"), password="secret")
        assert user.to_dict() == {
            "id": user.id,
            "email": {
                "address": "john.doe@gmail.com",
            },
            "password": "secret",
            "_version": -1,
        }
