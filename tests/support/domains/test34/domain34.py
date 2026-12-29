"""A domain with an invalid ``[lint].level`` value.

``protean check`` must reject the value with a CLI error (exit 1) before it runs
any diagnostics. It checks the ``--level`` flag the same way.
"""

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="TEST34")
domain.config["lint"] = {"level": "critical"}


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)
