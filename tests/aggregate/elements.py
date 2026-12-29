from datetime import datetime

from protean import Aggregate, Entity, Repository
from protean.fields import HasMany, HasOne, Reference, auto, field


class Role(Aggregate):
    name: str = field(max_length=15)
    created_on: datetime = field(default_factory=datetime.today)


class RoleClone(Aggregate):
    name: str = field(max_length=15)
    created_on: datetime = field(default_factory=datetime.today)


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21


class PersonRepository(Repository, part_of=Person):
    pass


class PersonAutoSSN(Aggregate):
    ssn: str = auto(identifier=True)
    name: str | None = field(max_length=25, default=None)


class PersonExplicitID(Aggregate):
    ssn: str = field(identifier=True, max_length=36)
    name: str | None = field(max_length=25, default=None)


class SubclassRole(Role):
    pass


class AbstractRole(Aggregate, abstract=True):
    foo: str | None = field(max_length=25, default=None)


class ConcreteRole(AbstractRole):
    bar: str | None = field(max_length=25, default=None)


class Post(Aggregate):
    content: str
    comments = HasMany("tests.aggregate.elements.Comment")
    author = Reference("tests.aggregate.elements.Author")


class Comment(Entity, part_of=Post):
    content: str | None = None
    added_on: datetime | None = None

    post = Reference("tests.aggregate.elements.Post")


class Account(Aggregate):
    email: str = field(identifier=True, max_length=255, unique=True)
    password: str = field(max_length=255)
    username: str | None = field(max_length=255, unique=True, default=None)
    author = HasOne("tests.aggregate.elements.Author")


class Author(Entity, part_of=Account):
    first_name: str = field(max_length=25)
    last_name: str | None = field(max_length=25, default=None)
    account = Reference("tests.aggregate.elements.Account")


class Profile(Entity, part_of=Account):
    about_me: str | None = None


class AccountWithId(Aggregate):
    email: str = field(max_length=255, unique=True)
    password: str = field(max_length=255)
    username: str | None = field(max_length=255, unique=True, default=None)
    author = HasOne("tests.aggregate.elements.Author")


class ProfileWithAccountId(Entity):
    about_me: str | None = None
    account = Reference("tests.aggregate.elements.AccountWithId")
