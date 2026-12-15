import re
from datetime import datetime

from sqlalchemy import Column, Text

from protean import Aggregate, DatabaseModel, ValueObject
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import DateTime, Integer, List, String
from protean.fields import ValueObject as ValueObjectField


class Person(Aggregate):
    first_name: String(max_length=50, required=True)
    last_name: String(max_length=50, required=True)
    age: Integer(default=21)
    created_at: DateTime(default=datetime.now())


class User(Aggregate):
    email: String(max_length=255, required=True, unique=True)
    password: String(max_length=3026)


class Email(ValueObject):
    REGEXP = r"\"?([-a-zA-Z0-9.`?{}]+@\w+\.\w+)\"?"

    address: String(max_length=254, required=True)

    @invariant.post
    def validate_email_address(self):
        if not bool(re.match(Email.REGEXP, self.address)):
            raise ValidationError({"address": ["email address"]})


class ComplexUser(Aggregate):
    email = ValueObjectField(Email, required=True)
    password: String(required=True, max_length=255)


class Provider(Aggregate):
    name: String()
    age: Integer()


class ProviderCustomModel(DatabaseModel, part_of=Provider, schema_name="adults"):
    name = Column(Text)


class Receiver(Aggregate):
    name: String()
    age: Integer()


class ListUser(Aggregate):
    email: String(max_length=255, required=True, unique=True)
    roles: List()  # The content type defaults to String.


class IntegerListUser(Aggregate):
    email: String(max_length=255, required=True, unique=True)
    roles: List(content_type=Integer)
