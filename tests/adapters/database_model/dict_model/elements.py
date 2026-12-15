import re

from protean import Aggregate, DatabaseModel, Repository, ValueObject
from protean.core.entity import invariant
from protean.exceptions import ValidationError
from protean.fields import Integer, String, Text
from protean.fields import ValueObject as ValueObjectField


class Person(Aggregate):
    first_name = String(max_length=50, required=True)
    last_name = String(max_length=50, required=True)
    age = Integer(default=21)


class PersonRepository(Repository):
    def find_adults(self, minimum_age: int = 21) -> list[Person]:
        return self.query.filter(age__gte=minimum_age).all().items


class Email(ValueObject):
    REGEXP = r"\"?([-a-zA-Z0-9.`?{}]+@\w+\.\w+)\"?"

    address = String(max_length=254, required=True)

    @invariant.post
    def validate_email_address(self):
        if not bool(re.match(Email.REGEXP, self.address)):
            raise ValidationError({"address": ["email address"]})


class User(Aggregate):
    email = ValueObjectField(Email, required=True)
    password = String(required=True, max_length=255)


class Provider(Aggregate):
    name = String()
    age = Integer()


class ProviderCustomModel(DatabaseModel, part_of=Provider, schema_name="adults"):
    name = Text()


class Receiver(Aggregate):
    name = String()
    age = Integer()


class Widget(Aggregate):
    name = String()
    weight = Integer()


class WidgetCustomModel(DatabaseModel, part_of=Widget):
    """A database model with attributes of its own.

    ``model_for`` must keep them when it rebuilds the model class with ``type()``.
    """

    @classmethod
    def from_entity(cls, entity) -> dict:
        item_dict = cls._entity_to_dict(entity)
        if item_dict.get("name"):
            item_dict["name"] = item_dict["name"].upper()
        return item_dict

    @staticmethod
    def custom_static() -> str:
        return "static-ok"

    @property
    def custom_property(self) -> str:
        return "property-ok"
