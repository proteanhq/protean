# --8<-- [start:full]
from typing import Any

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain()


class UserEvent(Aggregate):
    name: str | None = field(max_length=255, default=None)
    payload: dict[str, Any] | list[Any] = field(default_factory=dict)


# --8<-- [end:full]

domain.init()
