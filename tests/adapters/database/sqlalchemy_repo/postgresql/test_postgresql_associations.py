from datetime import UTC, datetime
from typing import Any

import pytest

from protean import Aggregate, Entity, ValueObject
from protean.core.unit_of_work import UnitOfWork
from protean.fields import field


class Post(Aggregate):
    content: str
    comments: list["Comment"] = field(default_factory=list)


class Comment(Entity, part_of=Post):
    content: str | None = None
    added_on: datetime | None = None


class Permission(ValueObject):
    dict_object: dict[str, Any] | list[Any] = field(default_factory=dict)


class Audit(Aggregate):
    permission: Permission | None = None


@pytest.mark.postgresql
def test_updating_a_has_many_association(test_domain):
    test_domain.register(Post)
    test_domain.register(Comment)
    test_domain.init(traverse=False)

    post_repo = test_domain.repository_for(Post)
    post = Post(content="bar")
    post.comments.append(Comment(content="foo", added_on=datetime.now(UTC)))
    post_repo.add(post)

    with UnitOfWork():
        refreshed_post = post_repo.get(post.id)
        assert refreshed_post is not None

        refreshed_comment = refreshed_post.comments[0]
        assert refreshed_comment is not None

        refreshed_comment.content = "baz"
        post_repo.add(refreshed_post)

    assert post_repo.get(post.id).comments[0].content == "baz"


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
    email: str | None = None


class Directory(Aggregate):
    contacts: dict[str, Contact] = field(default_factory=dict)


@pytest.mark.postgresql
def test_dict_of_value_objects_field_is_persisted_and_retrieved(test_domain):
    test_domain.register(Directory)
    test_domain.init(traverse=False)

    repo = test_domain.repository_for(Directory)
    directory = Directory(contacts={"home": Contact(email="a@b.com")})
    repo.add(directory)

    retrieved = repo.get(directory.id)
    assert retrieved.contacts == {"home": Contact(email="a@b.com")}
