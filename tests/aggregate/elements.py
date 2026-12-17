from datetime import datetime

from protean import Aggregate, Entity, Repository
from protean.fields import (
    Auto,
    DateTime,
    HasMany,
    HasOne,
    Integer,
    Reference,
    String,
    Text,
)


class Role(Aggregate):
    name: String(max_length=15, required=True)
    created_on: DateTime(default=datetime.today())


class RoleClone(Aggregate):
    name: String(max_length=15, required=True)
    created_on: DateTime(default=datetime.today())


class Person(Aggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)


class PersonRepository(Repository, part_of=Person):
    pass


class PersonAutoSSN(Aggregate):
    ssn: Auto(identifier=True)
    name: String(max_length=25)


class PersonExplicitID(Aggregate):
    ssn: String(max_length=36, identifier=True)
    name: String(max_length=25)


class SubclassRole(Role):
    pass


class AbstractRole(Aggregate, abstract=True):
    foo: String(max_length=25)


class ConcreteRole(AbstractRole):
    bar: String(max_length=25)


class Post(Aggregate):
    content: Text(required=True)
    comments = HasMany("tests.aggregate.elements.Comment")
    author = Reference("tests.aggregate.elements.Author")


class Comment(Entity, part_of=Post):
    content: Text()
    added_on: DateTime()

    post = Reference("tests.aggregate.elements.Post")


class Account(Aggregate):
    email: String(required=True, max_length=255, unique=True, identifier=True)
    password: String(required=True, max_length=255)
    username: String(max_length=255, unique=True)
    author = HasOne("tests.aggregate.elements.Author")


class Author(Entity, part_of=Account):
    first_name: String(required=True, max_length=25)
    last_name: String(max_length=25)
    account = Reference("tests.aggregate.elements.Account")


class Profile(Entity, part_of=Account):
    about_me: Text()
    account = Reference("tests.aggregate.elements.Account")


class AccountWithId(Aggregate):
    email: String(required=True, max_length=255, unique=True)
    password: String(required=True, max_length=255)
    username: String(max_length=255, unique=True)
    author = HasOne("tests.aggregate.elements.Author")


class ProfileWithAccountId(Entity):
    about_me: Text()
    account = Reference("tests.aggregate.elements.AccountWithId")
