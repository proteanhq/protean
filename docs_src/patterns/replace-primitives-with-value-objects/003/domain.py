from protean import Aggregate, Domain, ValueObject, invariant
from protean.fields import auto, field

domain = Domain(name="EmailValueObject")


# --8<-- [start:email]
from protean.exceptions import ValidationError


class Email(ValueObject):
    address: str = field(max_length=254)

    @invariant.post
    def must_be_valid_format(self):
        if not self.address or "@" not in self.address:
            raise ValidationError({"address": ["Must be a valid email address"]})

        local, _, domain_part = self.address.partition("@")
        if not local or not domain_part or "." not in domain_part:
            raise ValidationError({"address": ["Must be a valid email address"]})


class User(Aggregate):
    user_id: str = auto(identifier=True)
    email: Email


# --8<-- [end:email]


# --8<-- [start:usage]
def sign_up_valid_user():
    # Valid
    return User(email=Email(address="user@example.com"))


def sign_up_invalid_user():
    # Invalid: raises ValidationError at Email construction
    return User(email=Email(address="not-an-email"))


# --8<-- [end:usage]


domain.init()
