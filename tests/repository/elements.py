import re

from protean import Aggregate, Repository, ValueObject
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import Integer, String
from protean.fields import ValueObject as ValueObjectField


class Person(Aggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)


class PersonRepository(Repository, part_of=Person):
    def find_adults(self, minimum_age: int = 21) -> list[Person]:
        return self.query.filter(age__gte=minimum_age).all().items


class Email(ValueObject):
    REGEXP = r"\"?([-a-zA-Z0-9.`?{}]+@\w+\.\w+)\"?"

    address: String(max_length=254, required=True)

    @invariant.post
    def validate_email_address(self):
        if not bool(re.match(Email.REGEXP, self.address)):
            raise ValidationError({"address": ["email address"]})


class User(Aggregate):
    email = ValueObjectField(Email, required=True)
    password: String(required=True, max_length=255)
