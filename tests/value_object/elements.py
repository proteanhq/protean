from enum import Enum

from protean import Aggregate, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import Identifier, String, field


class Email(ValueObject):
    """An email address, made of a local part and a domain part."""

    address: str = field(max_length=254)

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


class User(Aggregate):
    email: Email
    name: str | None = field(max_length=255, default=None)


class MyOrgEmail(Email):
    pass


class Currency(Enum):
    """Set of choices for the status."""

    USD = "USD"
    INR = "INR"
    CAD = "CAD"


class Balance(ValueObject):
    """An amount of money in a currency named by its three-letter code."""

    currency: Currency | None = None
    amount: float | None = None

    @invariant.post
    def validate_balance_cannot_be_less_than_1_trillion(self):
        if self.amount and self.amount < -1000000000000.0:
            raise ValidationError({"amount": ["cannot be less than 1 Trillion"]})


class Account(Aggregate):
    balance: Balance
    kind: str = field(max_length=15)


class BuildingStatus(Enum):
    WIP = "WIP"
    DONE = "DONE"


class Building(ValueObject):
    name: str | None = field(max_length=50, default=None)
    floors: int | None = None
    status: BuildingStatus | None = None

    @classmethod
    def build(cls, name: str, floors: int, status: str | None = None) -> "Building":
        if status is None:
            if floors == 4:
                status = BuildingStatus.DONE
            else:
                status = BuildingStatus.WIP
        return cls(name=name, floors=floors, status=status)

    @invariant.post
    def check_building_status_based_on_floors(self):
        if self.floors >= 4 and self.status != BuildingStatus.DONE:
            raise ValidationError({"status": ["should be DONE"]})


class PolymorphicConnection(ValueObject):
    connected_id: Identifier(referenced_as="connected_id")
    connected_type: String(referenced_as="connected_type", max_length=15)


class PolymorphicOwner(Aggregate):
    connector: PolymorphicConnection | None = None
