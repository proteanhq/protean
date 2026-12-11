"""Domain module whose source uses deprecated names, for the DEPRECATED_IMPORT scan.

The rule finds a registered element's source file from its ``module`` and
parses it. It matches the ``Method`` and ``Nested`` serializer-field calls and
the ``protean.utils`` access below.

The uses are inside a method and a function that nothing calls. Importing this
module therefore raises no ``DeprecationWarning`` at run time. Only the static scan sees them.
``import protean.utils`` binds the module without calling its ``__getattr__``.
Only the attribute access inside ``_uses_deprecated_util`` reaches the
deprecated name.
"""

import protean.utils
from protean.core.aggregate import BaseAggregate
from protean.fields import Method, Nested, String


class DeprecatedUsageOrder(BaseAggregate):
    """Registered aggregate that makes the rule scan this module."""

    name = String(max_length=50)


class _LegacySerializer:
    def fields(self) -> dict[str, object]:
        return {
            "full_name": Method("full_name"),
            "address": Nested("Address"),
        }


def _uses_deprecated_util() -> object:
    return protean.utils.generate_identity()
