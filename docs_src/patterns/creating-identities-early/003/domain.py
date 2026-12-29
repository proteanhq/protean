from protean import Aggregate, Domain
from protean.fields import Auto

domain = Domain(name="CreatingIdentitiesEarlyMeasurements")

# --8<-- [start:function]
import time


def gen_epoch_id():
    return int(time.time() * 1000)


class Measurement(Aggregate):
    measurement_id: Auto(
        identifier=True,
        identity_strategy="function",
        identity_function=gen_epoch_id,
        identity_type="integer",
    )
    value: float | None = None


# --8<-- [end:function]

domain.init()
