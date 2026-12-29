"""A domain whose only warning names the domain and no element class.

``OrderPlaced`` is ``published=True``, and the domain configures no external
broker. ``PUBLISHED_NO_EXTERNAL_BROKER`` is then reported with ``element`` set
to the domain name. The domain name is not the fully qualified name of a
registered class, so it resolves to no source file. ``tests/cli/test_check.py``
uses it for a diagnostic with no location: SARIF ``locations: []`` and an
annotation with no ``file=``.
"""

from protean import Aggregate, Domain, Event
from protean.fields import field

domain = Domain(name="TEST39")


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)


class OrderPlaced(Event, part_of=Order, published=True):
    name: str | None = None
