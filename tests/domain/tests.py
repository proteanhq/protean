import datetime

import pytest

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.exceptions import (
    ConfigurationError,
    IncorrectUsageError,
    NotSupportedError,
)
from protean.fields import field
from protean.fields.association import _HasMany, _HasOne, _Reference
from protean.utils import _fully_qualified_name
from protean.utils.reflection import declared_fields

from .elements import UserAggregate, UserEntity, UserFoo, UserVO


class Post(Aggregate):
    content: str
    comments = _HasMany("Comment")


class Comment(Entity, part_of=Post):
    content: str | None = None
    added_on: datetime.datetime | None = None

    post = _Reference("Post")


class UnresolvedComment(Entity, part_of=Post):
    content: str | None = None
    added_on: datetime.datetime | None = None

    post = _Reference("Post")
    foo = _Reference("Foo")


class Account(Aggregate):
    email: str = field(identifier=True, max_length=255, unique=True)
    author = _HasOne("Author")


class Author(Entity, part_of=Account):
    first_name: str = field(max_length=25)
    last_name: str | None = field(max_length=25, default=None)
    account = _Reference("Account")


def test_domain_name():
    domain = Domain(name="Foo")

    assert domain.name == "Foo"


def test_domain_name_string():
    domain = Domain(name="Foo")

    assert str(domain) == "Domain: Foo"


def test_normalized_domain_name():
    data = [
        ("Foo", "foo"),
        ("Foo20", "foo20"),
        ("Foo 20", "foo_20"),
        ("FooBar", "foobar"),
        ("Foo Bar", "foo_bar"),
        ("Foo Bar Baz", "foo_bar_baz"),
        ("Foo-Bar", "foo_bar"),
        ("Foo_Bar", "foo_bar"),
        ("Foo Bar 20", "foo_bar_20"),
        ("Donald E. Knuth", "donald_e_knuth"),
        ("MyDomain", "mydomain"),
        ("My Domain", "my_domain"),
        ("My-Domain", "my_domain"),
        ("My Domain 1", "my_domain_1"),
        ("My Domain 1.0", "my_domain_1_0"),
    ]
    for name, result in data:
        domain = Domain(name=name)
        assert domain.normalized_name == result, f"Failed for {name}"


def test_camel_case_domain_name():
    data = [
        ("My Domain", "MyDomain"),
        ("my_domain", "MyDomain"),
        ("my-domain", "MyDomain"),
        ("foo", "Foo"),
        ("foo_bar", "FooBar"),
        ("foo_bar_baz", "FooBarBaz"),
        ("foo-bar-baz", "FooBarBaz"),
        ("foo-bar", "FooBar"),
        ("foo_bar_baz", "FooBarBaz"),
        ("foo-bar-baz", "FooBarBaz"),
        ("donald_e_knuth", "DonaldEKnuth"),
        ("donald-e-knuth", "DonaldEKnuth"),
        ("Donald E. Knuth", "DonaldEKnuth"),
        ("My Domain 1", "MyDomain1"),
        ("My Domain 1.0", "MyDomain10"),
    ]
    for name, result in data:
        domain = Domain(name=name)
        assert domain.camel_case_name == result, f"Failed for {name}"


class TestElementRegistration:
    def test_that_only_recognized_element_types_can_be_registered(self, test_domain):
        with pytest.raises(NotSupportedError) as exc:
            test_domain.registry.register_element(UserFoo)

        assert exc.value.args[0] == "Element `UserFoo` is not a valid element class"

    def test_register_aggregate_with_domain(self, test_domain):
        test_domain.registry.register_element(UserAggregate)

        assert test_domain.registry.aggregates != {}
        assert _fully_qualified_name(UserAggregate) in test_domain.registry.aggregates

    def test_register_entity_with_domain(self, test_domain):
        test_domain.registry.register_element(UserEntity)

        assert _fully_qualified_name(UserEntity) in test_domain.registry.entities

    def test_register_value_object_with_domain(self, test_domain):
        test_domain.registry.register_element(UserVO)

        assert _fully_qualified_name(UserVO) in test_domain.registry.value_objects

    def test_that_an_improperly_subclassed_element_cannot_be_registered(
        self, test_domain
    ):

        class Foo:
            pass

        class Bar(Foo):
            foo: str | None = None

        with pytest.raises(NotSupportedError) as exc:
            test_domain.register(Bar)

        assert exc.value.args[0] == "Element `Bar` is not a valid element class"

    def test_options_are_validated_on_element_declaration(self):
        """An unknown class keyword raises at the class statement."""
        with pytest.raises(ConfigurationError) as exc:

            class Foo(Aggregate, foo="bar"):
                foo: str | None = field(max_length=50, default=None)

        assert exc.value.args[0].startswith("Unknown class keyword(s) on `Foo`: `foo`.")


class TestDomainAnnotations:
    # The test folder of each element type covers the registration of its classes.

    def test_that_only_recognized_element_types_can_be_registered(self, test_domain):
        from enum import Enum

        class DummyElement(Enum):
            FOO = "FOO"

        class FooBar:
            foo: str | None = None

        with pytest.raises(IncorrectUsageError):
            test_domain._register_element(DummyElement.FOO, FooBar, part_of="foo")


class TestDomainLevelClassResolution:
    class TestWhenDomainIsActive:
        def test_that_unknown_class_reference_is_tracked_at_the_domain_level(
            self, test_domain
        ):
            test_domain.register(Post)

            assert "Comment" in test_domain._pending_class_resolutions
            # The content in _pending_class_resolutions is dict -> tuple (str, tuple) array
            # key: field name
            # value: tuple of (Resolution Type, (Field Object, Owning Domain Element)) for Associations
            # value: tuple of (Resolution Type, (Domain Element)) for Meta links
            assert (
                test_domain._pending_class_resolutions["Comment"][0][1][0]
                == declared_fields(Post)["comments"]
            )

        def test_that_class_referenced_is_resolved_as_soon_as_element_is_registered(
            self, test_domain
        ):
            test_domain.register(Post)

            assert isinstance(declared_fields(Post)["comments"].to_cls, str)

            assert isinstance(declared_fields(Comment)["post"].to_cls, str)

            assert (
                len(test_domain._pending_class_resolutions) == 1
            )  # Comment is not registered yet.

            test_domain.register(Comment)
            test_domain._resolve_references()

            assert declared_fields(Post)["comments"].to_cls == Comment
            assert declared_fields(Comment)["post"].to_cls == Post

            assert len(test_domain._pending_class_resolutions) == 0

    class TestWhenDomainHasNotBeenActivatedYet:
        @pytest.fixture(autouse=True)
        def test_domain(self):
            from protean.domain import Domain

            domain = Domain(name="Test")
            domain.config["databases"]["memory"] = {"provider": "memory"}
            yield domain

        def test_that_class_reference_is_tracked_at_the_domain_level(self):
            domain = Domain()
            try:
                domain.register(Post)

                assert isinstance(declared_fields(Post)["comments"].to_cls, str)

                domain.register(Comment)

                assert len(domain._pending_class_resolutions) == 2
                assert all(
                    field_name in domain._pending_class_resolutions
                    for field_name in ["Comment", "Post"]
                )
            finally:
                domain.close()

        def test_that_class_reference_is_resolved_on_domain_initialization(self):
            domain = Domain(name="Inline Domain")
            try:
                domain.register(Post)

                assert isinstance(declared_fields(Post)["comments"].to_cls, str)

                domain.register(Comment)

                domain.init(traverse=False)

                assert declared_fields(Post)["comments"].to_cls == Comment
                assert declared_fields(Comment)["post"].to_cls == Post

                assert len(domain._pending_class_resolutions) == 0
            finally:
                domain.close()

        def test_that_domain_throws_exception_on_unknown_class_references_during_activation(
            self,
        ):
            domain = Domain(name="Inline Domain")
            try:
                domain.register(Post)

                assert isinstance(declared_fields(Post)["comments"].to_cls, str)

                domain.register(UnresolvedComment)

                with pytest.raises(ConfigurationError) as exc:
                    domain.init(traverse=False)

                assert "Unresolved references" in exc.value.args[0]["element"]
                assert "Foo" in exc.value.args[0]["element"]
                assert "Comment.foo" in exc.value.args[0]["element"]

                # The exception skipped the exit of the domain context, so the test
                # pops the context from the stack.
                from protean.utils.globals import _domain_context_stack

                _domain_context_stack.pop()
            finally:
                domain.close()

    class TestWithDifferentTypesOfAssociations:
        def test_that_has_many_field_references_are_resolved(self, test_domain):
            test_domain.register(Post)
            test_domain.register(Comment)
            test_domain._resolve_references()

            assert declared_fields(Post)["comments"].to_cls == Comment
            assert declared_fields(Comment)["post"].to_cls == Post

            assert len(test_domain._pending_class_resolutions) == 0

        def test_that_has_one_field_references_are_resolved(self, test_domain):
            test_domain.register(Account)
            test_domain.register(Author)
            test_domain._resolve_references()

            assert declared_fields(Account)["author"].to_cls == Author
            assert declared_fields(Author)["account"].to_cls == Account

            assert len(test_domain._pending_class_resolutions) == 0
