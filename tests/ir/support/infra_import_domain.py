"""Domain module that imports from ``protean.adapters``.

INFRA_IMPORT_IN_DOMAIN finds each element's source file from its ``module``,
parses it and matches the ``protean.adapters`` import. The unused
``InlineBroker`` import is the coupling that the rule flags.

The classes are plain base-class subclasses, so the test can register them with
their ``__module__`` unchanged. ``find_spec`` resolves that ``__module__``.
``InfraOrder`` holds ``Money`` in a ``ValueObject`` field. ``Money`` is then in
the same cluster. The test that expects one finding per element then gets an
aggregate and a value object from this module.
"""

from protean.adapters.broker.inline import InlineBroker  # noqa: F401
from protean.core.aggregate import BaseAggregate
from protean.core.repository import BaseRepository
from protean.core.value_object import BaseValueObject
from protean.fields import String, ValueObject


class Money(BaseValueObject):
    amount = String(max_length=20)


class InfraOrder(BaseAggregate):
    name = String(max_length=50)
    money = ValueObject(Money)


class InfraOrderRepository(BaseRepository):
    """Repository in no cluster, which the rule finds only by scanning all registered elements."""
