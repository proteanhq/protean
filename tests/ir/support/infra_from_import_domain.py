"""Domain module that imports adapters as ``from protean import adapters``.

The rule matches ``protean.adapters`` in ``import protean.adapters`` and in
``from protean.adapters.x import Y``. In this form ``node.module`` is only
``protean``, so the rule also reads the imported alias names.
"""

from protean import adapters  # noqa: F401
from protean.core.aggregate import BaseAggregate
from protean.fields import String


class FromFormOrder(BaseAggregate):
    name = String(max_length=50)
