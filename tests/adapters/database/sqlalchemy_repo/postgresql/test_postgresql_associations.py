from datetime import UTC, datetime

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.core.unit_of_work import UnitOfWork
from protean.fields import DateTime, Dict, HasMany, Reference, Text
from protean.fields import ValueObject as ValueObjectField


class Post(Aggregate):
    content: Text(required=True)
    comments = HasMany("Comment")


class Comment(Entity, part_of=Post):
    content: Text()
    added_on: DateTime()

    post = Reference("Post")


class Permission(ValueObject):
    dict_object: Dict()


class Audit(Aggregate):
    permission = ValueObjectField(Permission)


@pytest.mark.postgresql
def test_updating_a_has_many_association(test_domain):
    test_domain.register(Post)
    test_domain.register(Comment)
    test_domain.init(traverse=False)

    post_repo = test_domain.repository_for(Post)
    post = Post(content="bar")
    post.add_comments(Comment(content="foo", added_on=datetime.now(UTC)))
    post_repo.add(post)

    with UnitOfWork():
        refreshed_post = post_repo.get(post.id)
        assert refreshed_post is not None

        refreshed_comment = refreshed_post.comments[0]
        assert refreshed_comment is not None

        refreshed_comment.content = "baz"
        refreshed_post.add_comments(refreshed_comment)
        post_repo.add(refreshed_post)


@pytest.mark.postgresql
def test_embedded_dict_field_in_value_object(test_domain):
    test_domain.register(Audit)
    test_domain.init(traverse=False)

    audit_repo = test_domain.repository_for(Audit)
    audit = Audit(permission=Permission(dict_object={"foo": "bar"}))
    audit_repo.add(audit)

    loaded = test_domain.repository_for(Audit).get(audit.id)
    assert loaded.permission == Permission(dict_object={"foo": "bar"})


class Contact(ValueObject):
    email: Text()


class Directory(Aggregate):
    contacts = Dict(value_type=ValueObjectField(Contact))


@pytest.mark.postgresql
def test_dict_of_value_objects_field_is_persisted_and_retrieved(test_domain):
    test_domain.register(Directory)
    test_domain.init(traverse=False)

    repo = test_domain.repository_for(Directory)
    directory = Directory(contacts={"home": Contact(email="a@b.com")})
    repo.add(directory)

    retrieved = repo.get(directory.id)
    assert retrieved.contacts == {"home": Contact(email="a@b.com")}
