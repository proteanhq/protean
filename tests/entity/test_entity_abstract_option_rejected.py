import pytest

from protean import Aggregate, Entity
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields import field
from protean.utils.reflection import declared_fields


class AbstractComment(Entity, abstract=True):
    body: str | None = None


class CommentWithoutAggregate(Entity):
    body: str | None = None


class CommentRegisteredAbstract(Entity):
    body: str | None = None


class Post(Aggregate):
    title: str | None = None
    comments: list["Comment"] = field(default_factory=list)
    reactions: list["Reaction"] = field(default_factory=list)


class Authored(Entity, abstract=True):
    author: str = field(max_length=50)


class Comment(Authored, Entity, part_of=Post):
    body: str | None = None


class Reaction(Authored, Entity, part_of=Post):
    emoji: str | None = field(max_length=8, default=None)


def test_registering_an_entity_with_abstract_marks_it_abstract(test_domain):
    test_domain.register(CommentRegisteredAbstract, abstract=True)

    assert CommentRegisteredAbstract.meta_.abstract is True
    with pytest.raises(NotSupportedError, match="marked abstract"):
        CommentRegisteredAbstract(body="Hi")


def test_an_entity_declared_with_abstract_cannot_be_instantiated(test_domain):
    """The `abstract` class keyword marks the entity abstract, so it cannot be instantiated."""
    assert AbstractComment.meta_.abstract is True
    with pytest.raises(NotSupportedError, match="marked abstract"):
        AbstractComment(body="Hi")


def test_declaring_an_entity_with_abstract_marks_it_abstract(test_domain):
    """An entity declared with the `abstract` class keyword is abstract and the domain initializes."""
    assert AbstractComment.meta_.abstract is True
    test_domain.init(traverse=False)


def test_an_entity_without_abstract_still_needs_an_aggregate(test_domain):
    with pytest.raises(IncorrectUsageError, match="needs to be associated"):
        test_domain.register(CommentWithoutAggregate)


def test_concrete_entities_inherit_fields_from_an_abstract_base(test_domain):
    test_domain.register(Post)

    assert "id" not in declared_fields(Authored)

    test_domain.register(Comment)
    test_domain.register(Reaction)

    test_domain.init(traverse=False)

    assert "author" in declared_fields(Comment)
    assert "author" in declared_fields(Reaction)
    entity_names = {record.name for record in test_domain.registry.entities.values()}
    assert entity_names == {"Comment", "Reaction"}

    post = Post(
        title="Hello",
        comments=[Comment(author="Ada", body="Nice")],
        reactions=[Reaction(author="Lin", emoji="+1")],
    )
    assert post.comments[0].author == "Ada"
    assert post.reactions[0].author == "Lin"
