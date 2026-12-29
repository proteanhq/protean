"""A domain whose ``[lint]`` value is a scalar.

``[lint]`` must be a TOML table. A scalar here would make the first ``[lint]``
config read crash with a bare ``AttributeError``. ``protean check`` must reject
it with a clean CLI error (exit 1), the same as its check of
``[lint].suppressions``.
"""

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="TEST37")
domain.config["lint"] = 5


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)
