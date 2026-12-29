"""Domain module that imports adapters as ``from protean import adapters``.

The rule matches ``protean.adapters`` in ``import protean.adapters`` and in
``from protean.adapters.x import Y``. In this form ``node.module`` is only
``protean``, so the rule also reads the imported alias names.
"""

from protean import Aggregate, adapters  # noqa: F401
from protean.fields import field


class FromFormOrder(Aggregate):
    name: str | None = field(max_length=50, default=None)
