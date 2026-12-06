"""Entities take the ``abstract`` option, as aggregates do.

An abstract entity is a base that holds shared fields. It names no aggregate,
gets no ``id`` from a class statement, and its concrete subclasses register.
"""

import pytest

from protean import Entity
from protean.core.entity import BaseEntity
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields import HasMany, String
from protean.utils.reflection import declared_fields


def test_registering_an_entity_with_abstract_marks_it_abstract(test_domain):
    class Comment(BaseEntity):
        body = String()

    test_domain.register(Comment, abstract=True)

    assert Comment.meta_.abstract is True
    with pytest.raises(NotSupportedError, match="marked abstract"):
        Comment(body="Hi")


def test_decorating_an_entity_with_abstract_marks_it_abstract(test_domain):
    @test_domain.entity(abstract=True)
    class Comment:
        body = String()

    assert Comment.meta_.abstract is True
    test_domain.init(traverse=False)


def test_an_entity_without_abstract_still_needs_an_aggregate(test_domain):
    with pytest.raises(IncorrectUsageError, match="needs to be associated"):

        @test_domain.entity
        class Comment:
            body = String()


def test_concrete_entities_inherit_fields_from_an_abstract_base(test_domain):
    @test_domain.aggregate
    class Post:
        title = String()
        comments = HasMany("Comment")
        reactions = HasMany("Reaction")

    class Authored(Entity, abstract=True):
        author = String(max_length=50, required=True)

    assert "id" not in declared_fields(Authored)

    @test_domain.entity(part_of=Post)
    class Comment(Authored):
        body = String()

    @test_domain.entity(part_of=Post)
    class Reaction(Authored):
        emoji = String(max_length=8)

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
