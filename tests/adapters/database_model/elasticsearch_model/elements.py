import re
from datetime import datetime

from elasticsearch.dsl import Keyword, Text

from protean import Aggregate, DatabaseModel, ValueObject
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import DateTime, Integer, String
from protean.fields import Text as ProteanText
from protean.fields import ValueObject as ValueObjectField


class Person(Aggregate):
    first_name = String(max_length=50, required=True)
    last_name = String(max_length=50, required=True)
    age = Integer(default=21)
    created_at = DateTime(default=datetime.now())


class Alien(Aggregate):
    first_name = String(max_length=50, required=True)
    last_name = String(max_length=50, required=True)
    age = Integer(default=21)


class User(Aggregate):
    email = String(max_length=255, required=True, unique=True)
    password = String(max_length=3026)


class Email(ValueObject):
    REGEXP = r"\"?([-a-zA-Z0-9.`?{}]+@\w+\.\w+)\"?"

    address = String(max_length=254, required=True)

    @invariant.post
    def validate_email_address(self):
        if not bool(re.match(Email.REGEXP, self.address)):
            raise ValidationError({"address": ["email address"]})


class ComplexUser(Aggregate):
    email = ValueObjectField(Email, required=True)
    password = String(required=True, max_length=255)


class Provider(Aggregate):
    name = ProteanText()
    about = ProteanText()


class ProviderCustomModel(DatabaseModel, part_of=Provider, schema_name="providers"):
    id = Keyword()
    name = Text(fields={"raw": Keyword()})
    about = Text()


class Receiver(Aggregate):
    name = String()
    age = Integer()
