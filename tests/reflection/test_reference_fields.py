import pytest

from protean import Aggregate, Entity
from protean.exceptions import IncorrectUsageError
from protean.fields import Integer, Reference, String
from protean.utils.reflection import reference_fields


class Account(Aggregate):
    email: String(max_length=255, required=True)
    password: String(max_length=255, required=True)


class Author(Entity, part_of="Post"):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50)
    account = Reference(Account)


class Post(Aggregate):
    title: String(max_length=100, required=True)
    content: String(max_length=500)
    author = Reference(Author)


class PersonWithoutReferences(Aggregate):
    name: String(max_length=50, required=True)
    age: Integer()


class ArticleWithMultipleRefs(Aggregate):
    title: String(max_length=100)
    author = Reference(Author)
    reviewer = Reference(Author)


class BookWithStringRef(Aggregate):
    title: String(max_length=100)
    author = Reference("Author")


def test_reference_fields():
    ref_fields = reference_fields(Author)

    assert len(ref_fields) == 1
    assert "account" in ref_fields
    assert isinstance(ref_fields["account"], Reference)


def test_reference_fields_multiple_references():

    ref_fields = reference_fields(ArticleWithMultipleRefs)

    assert len(ref_fields) == 2
    assert "author" in ref_fields
    assert "reviewer" in ref_fields
    assert all(isinstance(field, Reference) for field in ref_fields.values())


def test_reference_fields_on_element_without_references():
    ref_fields = reference_fields(PersonWithoutReferences)

    assert len(ref_fields) == 0
    assert ref_fields == {}


def test_reference_fields_on_instance(test_domain):
    test_domain.register(Post)
    test_domain.register(Author)
    author = Author(first_name="John", last_name="Doe")
    ref_fields = reference_fields(author)

    # ``Author`` declares no ``Reference`` to its parent ``Post``, so
    # registration adds the generated ``post`` link.
    assert set(ref_fields) == {"account", "post"}
    assert all(isinstance(field, Reference) for field in ref_fields.values())


def test_reference_fields_excludes_non_reference_fields():
    ref_fields = reference_fields(Post)

    assert len(ref_fields) == 1
    assert "author" in ref_fields
    assert "title" not in ref_fields
    assert "content" not in ref_fields
    assert isinstance(ref_fields["author"], Reference)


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
    assert isinstance(ref_fields["author"], Reference)
