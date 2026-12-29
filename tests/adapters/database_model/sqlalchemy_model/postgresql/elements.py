import re
from datetime import datetime

from sqlalchemy import Column, Text

from protean import Aggregate, DatabaseModel, ValueObject
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import List, field


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21
    created_at: datetime = field(default=datetime.now())


class User(Aggregate):
    email: str = field(max_length=255, unique=True)
    password: str | None = field(max_length=3026, default=None)


class Email(ValueObject):
    REGEXP = r"\"?([-a-zA-Z0-9.`?{}]+@\w+\.\w+)\"?"

    address: str = field(max_length=254)

    @invariant.post
    def validate_email_address(self):
        if not bool(re.match(Email.REGEXP, self.address)):
            raise ValidationError({"address": ["email address"]})


class ComplexUser(Aggregate):
    email: Email
    password: str = field(max_length=255)


class Provider(Aggregate):
    name: str | None = None
    age: int | None = None


class ProviderCustomModel(DatabaseModel, part_of=Provider, schema_name="adults"):
    name = Column(Text)


class Receiver(Aggregate):
    name: str | None = None
    age: int | None = None


class ListUser(Aggregate):
    email: str = field(max_length=255, unique=True)
    roles: List()  # Takes a datetime item, which list[Any] refuses.


class IntegerListUser(Aggregate):
    email: str = field(max_length=255, unique=True)
    roles: list[int] = field(default_factory=list)
