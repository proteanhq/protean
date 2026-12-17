import pytest

from protean import Aggregate, Entity
from protean.exceptions import ConfigurationError
from protean.fields import HasMany, String

# A custom model attaches to an entity through
# ``@domain.database_model(part_of=<Entity>)``.


def test_registering_an_entity_with_database_model_raises(test_domain):
    class Post(Aggregate):
        title = String()

    test_domain.register(Post)

    class Comment(Entity, part_of=Post, database_model="CommentModel"):
        body = String()

    with pytest.raises(ConfigurationError) as exc:
        test_domain.register(Comment)

    assert "Unknown option" in str(exc.value)
    assert "database_model" in str(exc.value)


def test_decorating_an_entity_with_database_model_raises(test_domain):
    class Post(Aggregate):
        title = String()

    test_domain.register(Post)

    with pytest.raises(ConfigurationError) as exc:

        class Comment(Entity, part_of=Post, database_model="CommentModel"):
            body = String()

        test_domain.register(Comment)

    assert "Unknown option" in str(exc.value)
    assert "database_model" in str(exc.value)


def test_an_entity_without_the_option_registers(test_domain):
    class Post(Aggregate):
        title = String()
        comments = HasMany("Comment")

    test_domain.register(Post)

    class Comment(Entity, part_of=Post):
        body = String()

    test_domain.register(Comment)

    assert Comment.meta_.part_of is Post
    assert "database_model" not in dict(Comment.meta_)
