# --8<-- [start:full]
from typing import Any

from protean import Aggregate, Domain
from protean.fields import String, field

domain = Domain()


class Metric(Aggregate):
    name: String(max_length=100, required=True)
    score: float = 0.0
    metadata: dict[str, Any] = field(default_factory=dict)


# --8<-- [end:full]

domain.init()
