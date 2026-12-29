"""Domain module whose only ``protean.adapters`` imports are guarded.

One import is under a ``TYPE_CHECKING`` guard, and one is inside a method body.
Both are the usual forms that avoid module-level coupling at run time.
``INFRA_IMPORT_IN_DOMAIN`` must not flag this module.
"""

from typing import TYPE_CHECKING

from protean import Aggregate
from protean.fields import field

if TYPE_CHECKING:
    from protean.adapters.broker.inline import InlineBroker  # noqa: F401


class GuardedOrder(Aggregate):
    name: str | None = field(max_length=50, default=None)

    def _lazy_broker(self) -> type:
        from protean.adapters.broker.inline import InlineBroker

        return InlineBroker
