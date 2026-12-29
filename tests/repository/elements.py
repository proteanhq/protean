import re

from protean import Aggregate, Repository, ValueObject
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import field


class Person(Aggregate):
    first_name: str = field(max_length=50)
    last_name: str = field(max_length=50)
    age: int = 21


class PersonRepository(Repository, part_of=Person):
    def find_adults(self, minimum_age: int = 21) -> list[Person]:
        return self.query.filter(age__gte=minimum_age).all().items


class Email(ValueObject):
    REGEXP = r"\"?([-a-zA-Z0-9.`?{}]+@\w+\.\w+)\"?"

    address: str = field(max_length=254)

    @invariant.post
    def validate_email_address(self):
        if not bool(re.match(Email.REGEXP, self.address)):
            raise ValidationError({"address": ["email address"]})


class User(Aggregate):
    email: Email
    password: str = field(max_length=255)
