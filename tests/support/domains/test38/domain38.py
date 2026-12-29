"""A domain where one diagnostic code is reported for two elements.

``Order`` and ``Invoice`` are bare aggregates with no command handler and no
invariants. ``AGGREGATE_WITHOUT_COMMAND_HANDLER`` and
``AGGREGATE_NO_INVARIANTS`` are each reported once per aggregate.
``tests/cli/test_check.py`` uses it to show that the SARIF and annotation
emitters collapse a repeated code to one ``reportingDescriptor``. The
descriptor comes from the first occurrence.
"""

from protean import Aggregate, Domain
from protean.fields import field

domain = Domain(name="TEST38")


class Order(Aggregate):
    name: str | None = field(max_length=100, default=None)


class Invoice(Aggregate):
    reference: str | None = field(max_length=100, default=None)
