# --8<-- [start:full]
from protean import Aggregate, Domain
from protean.fields import auto
from protean.utils import IdentityType

domain = Domain()

# Customize the identity type
domain.config["identity_type"] = IdentityType.INTEGER.value


class User(Aggregate):
    user_id: int = auto(identifier=True)
    name: str
    subscribed: bool = False


# --8<-- [end:full]

domain.init()
