"""A domain with a malformed ``[lint].suppressions`` value.

Each suppression count must be a non-negative integer. A string count would
crash the IR build. ``protean check`` must reject it with a clean CLI error
(exit 1), the same as its check of ``[lint].level``.
"""

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="TEST36")
domain.config["lint"] = {"suppressions": {"AGGREGATE_WITHOUT_COMMAND_HANDLER": "3"}}


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)
