import re
import uuid
from datetime import datetime

from protean import Aggregate, Repository, ValueObject
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import auto, field


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21
    created_at: datetime = field(default=datetime.now())


class PersonRepository(Repository, part_of=Person):
    pass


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
    password: str = field(max_length=255)
    # The golden DDL file pins the column order: the identifier, then the email.
    id: uuid.UUID = auto(identifier=True)
    email: Email
