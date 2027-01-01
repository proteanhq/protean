import pytest

from protean import Aggregate, Entity
from protean.exceptions import IncorrectUsageError
from protean.fields import field
from protean.fields.association import _Reference
from protean.utils.reflection import reference_fields


class Account(Aggregate):
    email: str = field(max_length=255)
    password: str = field(max_length=255)


class Author(Entity, part_of="Post"):
    first_name: str = field(max_length=50)
    last_name: str | None = field(max_length=50, default=None)
    account = _Reference(Account)


class Post(Aggregate):
    title: str = field(max_length=100)
    content: str | None = field(max_length=500, default=None)
    author = _Reference(Author)


class PersonWithoutReferences(Aggregate):
    name: str = field(max_length=50)
    age: int | None = None


class ArticleWithMultipleRefs(Aggregate):
    title: str | None = field(max_length=100, default=None)
    author = _Reference(Author)
    reviewer = _Reference(Author)


class BookWithStringRef(Aggregate):
    title: str | None = field(max_length=100, default=None)
    author = _Reference("Author")


def test_reference_fields():
    ref_fields = reference_fields(Author)

    assert len(ref_fields) == 1
    assert "account" in ref_fields
    assert isinstance(ref_fields["account"], _Reference)


def test_reference_fields_multiple_references():

    ref_fields = reference_fields(ArticleWithMultipleRefs)

    assert len(ref_fields) == 2
    assert "author" in ref_fields
    assert "reviewer" in ref_fields
    assert all(isinstance(field, _Reference) for field in ref_fields.values())


def test_reference_fields_on_element_without_references():
    ref_fields = reference_fields(PersonWithoutReferences)

    assert len(ref_fields) == 0
    assert ref_fields == {}


def test_reference_fields_on_instance(test_domain):
    test_domain.register(Post)
    test_domain.register(Author)
    author = Author(first_name="John", last_name="Doe")
    ref_fields = reference_fields(author)

    # ``Author`` declares no link to its parent ``Post``, so
    # registration adds the generated ``post`` link.
    assert set(ref_fields) == {"account", "post"}
    assert all(isinstance(field, _Reference) for field in ref_fields.values())


def test_reference_fields_excludes_non_reference_fields():
    ref_fields = reference_fields(Post)

    assert len(ref_fields) == 1
    assert "author" in ref_fields
    assert "title" not in ref_fields
    assert "content" not in ref_fields
    assert isinstance(ref_fields["author"], _Reference)


def test_reference_fields_on_non_element():
    class Dummy:
        pass

    with pytest.raises(IncorrectUsageError) as exception:
        reference_fields(Dummy)

    assert exception.value.args[0] == (
        "<class 'test_reference_fields.test_reference_fields_on_non_element.<locals>.Dummy'> "
        "does not have fields"
    )


def test_reference_fields_with_string_reference():

    ref_fields = reference_fields(BookWithStringRef)

    assert len(ref_fields) == 1
    assert "author" in ref_fields
    assert isinstance(ref_fields["author"], _Reference)
