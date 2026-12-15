# --8<-- [start:full]
import time

from protean import Aggregate, Domain
from protean.fields import Auto, String

domain = Domain()


def gen_id():  # (1)
    return int(time.time() * 1000)


class User(Aggregate):
    user_id: Auto(
        identifier=True,
        identity_strategy="function",  # (2)
        identity_function=gen_id,
        identity_type="integer",
    )
    name: String(required=True)


# --8<-- [end:full]

domain.init()
