from protean import Aggregate, Domain, ValueObject, invariant
from protean.exceptions import ValidationError
from protean.fields import Auto, String
from protean.fields import ValueObject as ValueObjectField

domain = Domain(name="ValidationOnValueObjects")


# --8<-- [start:value_objects]
class Email(ValueObject):
    address: String(required=True, max_length=254)

    @invariant.post
    def must_be_valid(self):
        if "@" not in self.address:
            raise ValidationError({"address": ["Invalid email"]})


class Phone(ValueObject):
    number: String(required=True, max_length=20)

    @invariant.post
    def must_be_valid(self):
        digits = self.number.replace("+", "").replace("-", "").replace(" ", "")
        if not digits.isdigit():
            raise ValidationError({"number": ["Invalid phone number"]})


class User(Aggregate):
    user_id: Auto(identifier=True)
    email = ValueObjectField(Email, required=True)
    phone = ValueObjectField(Phone)
    # No email or phone validation invariants needed on User


# --8<-- [end:value_objects]

domain.init()
