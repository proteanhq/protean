from enum import Enum

from protean import invariant
from protean.core.aggregate import BaseAggregate
from protean.core.value_object import BaseValueObject
from protean.exceptions import ValidationError
from protean.fields import Float, Identifier, Integer, String, ValueObject


class Email(BaseValueObject):
    """An email address, made of a local part and a domain part."""

    address: String(max_length=254, required=True)

    @classmethod
    def from_address(cls, address):
        if not cls.validate(address):
            raise ValueError("Email address is invalid")

        return cls(address=address)

    @classmethod
    def validate(cls, address):
        return not (
            not isinstance(address, str)
            or "@" not in address
            or address.count("@") > 1
            or len(address) > 255
        )


class User(BaseAggregate):
    email = ValueObject(Email, required=True)
    name: String(max_length=255)


class MyOrgEmail(Email):
    pass


class Currency(Enum):
    """Set of choices for the status."""

    USD = "USD"
    INR = "INR"
    CAD = "CAD"


class Balance(BaseValueObject):
    """An amount of money in a currency named by its three-letter code."""

    currency: String(max_length=3, choices=Currency)
    amount: Float()

    @invariant.post
    def validate_balance_cannot_be_less_than_1_trillion(self):
        if self.amount and self.amount < -1000000000000.0:
            raise ValidationError({"amount": ["cannot be less than 1 Trillion"]})


class Account(BaseAggregate):
    balance = ValueObject(Balance, required=True)
    kind: String(max_length=15, required=True)


class BuildingStatus(Enum):
    WIP = "WIP"
    DONE = "DONE"


class Building(BaseValueObject):
    name: String(max_length=50)
    floors: Integer()
    status: String(choices=BuildingStatus)

    def defaults(self):
        if not self.status:
            if self.floors == 4:
                self.status = BuildingStatus.DONE.value
            else:
                self.status = BuildingStatus.WIP.value

    @invariant.post
    def check_building_status_based_on_floors(self):
        if self.floors >= 4 and self.status != BuildingStatus.DONE.value:
            raise ValidationError({"status": ["should be DONE"]})


class PolymorphicConnection(BaseValueObject):
    connected_id: Identifier(referenced_as="connected_id")
    connected_type: String(referenced_as="connected_type", max_length=15)


class PolymorphicOwner(BaseAggregate):
    connector = ValueObject(PolymorphicConnection)
