from datetime import date, datetime

import pytest

from protean import Aggregate, Entity
from protean.exceptions import NotSupportedError, ValidationError
from protean.fields import field
from protean.utils import _fully_qualified_name, _utcnow_func
from protean.utils.reflection import declared_fields


class PostWithoutComments(Aggregate):
    name: str | None = field(max_length=50, default=None)


class Person(Aggregate):
    email: str | None = field(max_length=255, unique=True, default=None)


class TimeStampedWithoutId(Aggregate, auto_add_id_field=False):
    created_at: datetime = field(default_factory=_utcnow_func)
    updated_at: datetime = field(default_factory=_utcnow_func)


class User(Aggregate, abstract=True):
    email: str = field(identifier=True, max_length=255)
    name: str | None = field(max_length=55, default=None)


class Post(Aggregate):
    name: str | None = field(max_length=50, default=None)
    created_on: date = field(default_factory=date.today)

    comments: list["Comment"] = field(default_factory=list)


class Comment(Entity, part_of=Post):
    content: str | None = field(max_length=500, default=None)


class TestAggregateRegistration:
    def test_defining_aggregate_with_domain_decorator(self, test_domain):
        @test_domain.aggregate
        class Post(Aggregate):
            name: str | None = field(max_length=50, default=None)

        assert _fully_qualified_name(Post) in test_domain.registry.aggregates

    def test_manual_registration_of_aggregate_with_domain(self, test_domain):
        test_domain.register(PostWithoutComments)

        assert (
            _fully_qualified_name(PostWithoutComments)
            in test_domain.registry.aggregates
        )


class TestAggregateFieldDeclarations:
    pass


class TestAggregateFieldOptions:
    def test_unique_validation(self, test_domain):
        test_domain.register(Person)

        p1 = Person(email="john.doe@example.com")
        test_domain.repository_for(Person).add(p1)
        p2 = Person(email="john.doe@example.com")

        with pytest.raises(ValidationError):
            test_domain.repository_for(Person).add(p2)


class TestAggregateInitialization:
    pass


class TestAggregateIdentity:
    def test_exception_on_multiple_identifiers(self):
        with pytest.raises(NotSupportedError) as exc:

            class Person(Aggregate):
                email: str = field(identifier=True, max_length=255)
                username: str = field(identifier=True, max_length=255)

        assert "Only one identifier field is allowed" in exc.value.args[0]["_entity"][0]

    def test_that_abstract_aggregates_get_an_id_field_by_default(self, test_domain):
        @test_domain.aggregate(abstract=True)
        class TimeStamped:
            created_at: datetime = field(default_factory=_utcnow_func)
            updated_at: datetime = field(default_factory=_utcnow_func)

        assert "id" in declared_fields(TimeStamped)

    def test_that_an_aggregate_can_opt_to_have_no_id_field_by_default(
        self, test_domain
    ):
        test_domain.register(TimeStampedWithoutId)

        assert "id" not in declared_fields(TimeStampedWithoutId)

    def test_that_abstract_aggregates_can_have_an_explicit_id_field(self):
        assert "email" in declared_fields(User)


class TestAggregateMeta:
    class TestAggregateMetaInClassDefinition:
        pass

    class TestAggregateMetaSuppliedInDecorator:
        pass


class TestAggregateAssociations:
    def test_has_many(self, test_domain):
        test_domain.register(Post)
        test_domain.register(Comment)

        test_domain.init(traverse=False)

        post = Post(name="The World")
        test_domain.repository_for(Post).add(post)

        post.comments.append(Comment(content="This is a great post!"))
        test_domain.repository_for(Post).add(post)

        refreshed_post = test_domain.repository_for(Post).get(post.id)
        print(list(refreshed_post.comments))
