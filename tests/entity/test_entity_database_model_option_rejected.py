import pytest

from protean import Aggregate, Entity
from protean.core.entity import BaseEntity
from protean.exceptions import ConfigurationError
from protean.fields import field

# A custom model attaches to an entity through
# ``@domain.database_model(part_of=<Entity>)``.


class Post(Aggregate):
    title: str | None = None
    comments: list["Comment"] = field(default_factory=list)


class Comment(Entity, part_of=Post):
    body: str | None = None


def test_registering_an_entity_with_database_model_raises(test_domain):
    test_domain.register(Post)

    class Comment(BaseEntity):
        body: str | None = None

    with pytest.raises(ConfigurationError) as exc:
        test_domain.register(Comment, part_of=Post, database_model="CommentModel")

    assert "Unknown option" in str(exc.value)
    assert "database_model" in str(exc.value)


def test_declaring_an_entity_with_database_model_raises(test_domain):
    """The class statement rejects `database_model` as an unknown class keyword."""
    with pytest.raises(ConfigurationError) as exc:

        class Comment(Entity, part_of=Post, database_model="CommentModel"):
            body: str | None = None

    assert "Unknown class keyword" in str(exc.value)
    assert "database_model" in str(exc.value)


def test_an_entity_without_the_option_registers(test_domain):
    test_domain.register(Post)
    test_domain.register(Comment)

    assert Comment.meta_.part_of is Post
    assert "database_model" not in dict(Comment.meta_)
