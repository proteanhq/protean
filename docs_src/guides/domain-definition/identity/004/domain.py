# --8<-- [start:domain]
import time

from protean import Aggregate, Domain
from protean.fields import field


def epoch_ms_id() -> int:
    return int(time.time() * 1000)


domain = Domain(
    name="Launches",
    config={
        "identity_strategy": "function",
        "identity_type": "integer",
    },
    identity_function=epoch_ms_id,
)


class Event(Aggregate):
    name: str = field(max_length=100)


# --8<-- [end:domain]

domain.init()
