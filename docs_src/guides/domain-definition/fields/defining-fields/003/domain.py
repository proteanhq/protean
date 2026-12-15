# --8<-- [start:full]
from typing import Annotated

from pydantic import Field

from protean import Aggregate, Domain
from protean.fields import String

domain = Domain()


class Metric(Aggregate):
    name: String(max_length=100, required=True)
    score: float = 0.0
    metadata: Annotated[dict, Field(default_factory=dict)]


# --8<-- [end:full]

domain.init()
