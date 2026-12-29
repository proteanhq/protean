import re
from datetime import datetime

from elasticsearch.dsl import Keyword, Text

from protean import Aggregate, DatabaseModel, ValueObject
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import field


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21
    created_at: datetime = field(default=datetime.now())


class Alien(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21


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
    about: str | None = None


class ProviderCustomModel(DatabaseModel, part_of=Provider, schema_name="providers"):
    id = Keyword()
    name = Text(fields={"raw": Keyword()})
    about = Text()


class Receiver(Aggregate):
    name: str | None = None
    age: int | None = None
