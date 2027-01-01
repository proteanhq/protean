from protean import Aggregate, Domain, invariant
from protean.fields import auto

domain = Domain(name="EmailOnUser")


# --8<-- [start:user]
from protean.exceptions import ValidationError


class User(Aggregate):
    user_id: str = auto(identifier=True)
    email: str

    @invariant.post
    def email_must_be_valid(self):
        if self.email and "@" not in self.email:
            raise ValidationError({"email": ["Invalid email address"]})


# --8<-- [end:user]

domain.init()
