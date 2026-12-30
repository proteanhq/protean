from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="CreatingIdentitiesEarlyMeasurements")

# --8<-- [start:function]
import time


def gen_epoch_id():
    return int(time.time() * 1000)


class Measurement(Aggregate):
    measurement_id: int = field(identifier=True, default_factory=gen_epoch_id)
    value: float | None = None


# --8<-- [end:function]

domain.init()
