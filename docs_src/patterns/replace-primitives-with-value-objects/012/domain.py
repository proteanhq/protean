from protean import Aggregate, Domain, ValueObject, invariant
from protean.fields import auto, field

domain = Domain(name="ValidationOnValueObjects")


# --8<-- [start:value_objects]
from protean.exceptions import ValidationError


class Email(ValueObject):
    address: str = field(max_length=254)

    @invariant.post
    def must_be_valid(self):
        if "@" not in self.address:
            raise ValidationError({"address": ["Invalid email"]})


class Phone(ValueObject):
    number: str = field(max_length=20)

    @invariant.post
    def must_be_valid(self):
        digits = self.number.replace("+", "").replace("-", "").replace(" ", "")
        if not digits.isdigit():
            raise ValidationError({"number": ["Invalid phone number"]})


class User(Aggregate):
    user_id: str = auto(identifier=True)
    email: Email
    phone: Phone | None = None
    # No email or phone validation invariants needed on User


# --8<-- [end:value_objects]

domain.init()
