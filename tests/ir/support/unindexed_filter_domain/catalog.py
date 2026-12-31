"""Method bodies for the UNINDEXED_FILTER_PATH tests of the filter-path join.

The test registers each element as a domain, the same as for
``behavioral_domain.behavior``. Each name then resolves to a registered element
FQN. The rule needs that FQN to recognize a repository query. ``Order`` carries the
indexes that most tests read. ``OrderWithSuppressChecks`` carries
``suppress_checks``, and ``OrderWithRawIndex`` has a database model with a raw
index. Each has a repository that filters on ``name``. This source holds only the call sites that the rule reads.
"""

from typing import Any

from protean import (
    Aggregate,
    ApplicationService,
    DatabaseModel,
    Event,
    Repository,
    ValueObject,
)
from protean.core.index import Index
from protean.fields import auto, field
from protean.fields.association import _Reference


class Order(Aggregate, indexes=[Index("status"), Index("channel", "region")]):
    order_id: str = auto(identifier=True)
    status: str | None = field(max_length=20, default=None)
    channel: str | None = field(max_length=20, default=None)
    region: str | None = field(max_length=20, default=None)
    name: str | None = field(max_length=50, default=None)


class Account(Aggregate):
    account_id: str = auto(identifier=True)
    email: str | None = field(max_length=100, unique=True, default=None)
    city: str | None = field(max_length=50, default=None)


class OrderRepository(Repository, part_of=Order):
    def filter_indexed(self) -> None:
        # A query rooted on ``self`` (join case 3) on an indexed field: covered.
        self._dao.filter(status="open")

    def filter_plain(self) -> None:
        # A query rooted on ``self`` (join case 3) on a field with no index:
        # flagged.
        self._dao.filter(name="widget")

    def filter_leading_composite(self) -> None:
        # The leading column of a composite index: covered.
        self._dao.filter(channel="web")

    def filter_nonleading_composite(self) -> None:
        # A non-leading column of a composite index on its own: flagged.
        self._dao.filter(region="emea")

    def get_identity(self) -> None:
        # The identifier field has an implicit index.
        self._dao.get(order_id="1")

    def get_plain(self) -> None:
        # A flagged ``get`` on a plain field shows that the rule reads queries
        # beyond ``filter``.
        self._dao.get(name="widget")

    def filter_operator_lookup(self) -> None:
        # The rule strips the ``__contains`` lookup and flags the base field
        # ``name``, which has no index.
        self._dao.filter(name__contains="widget")

    def filter_indexed_operator_lookup(self) -> None:
        # ``status__in`` strips to the indexed ``status``, so the rule does not
        # flag it.
        self._dao.filter(status__in=["open", "closed"])

    def filter_dynamic(self, **filters: str) -> None:
        # A ``**filters`` query names no field, so the rule skips it.
        self._dao.filter(**filters)

    def filter_variable(self, rows: Any) -> None:
        # The receiver of a plain parameter is UNKNOWN (join case 4), so the rule
        # skips it. The field has no index, so a rule without the receiver-role
        # guard would flag it.
        rows.filter(name="widget")

    def filter_twice(self) -> None:
        # Two call sites on one plain field show one finding per call site.
        self._dao.filter(name="a")
        self._dao.filter(name="b")


class AccountRepository(Repository, part_of=Account):
    def filter_unique(self) -> None:
        # A unique constraint indexes a ``unique`` field.
        self._dao.filter(email="a@b.com")

    def filter_plain(self) -> None:
        # A field with no index: flagged.
        self._dao.filter(city="paris")


class OrderService(ApplicationService, part_of=Order):
    def by_plain_field(self) -> None:
        # The receiver ``Order`` names the aggregate class (join case 2). The rule
        # parses the whole package, so the receiver resolves to the registered
        # aggregate FQN.
        Order.filter(name="widget")

    def by_variable(self, rows: Any) -> None:
        # The receiver of a plain parameter is UNKNOWN, so the rule skips it.
        # This method is the negative case for ``OrderService``.
        rows.filter(name="widget")


class OrderPlaced(Event, part_of=Order):
    """Registered event that a filter uses as its receiver.

    The rule skips a filter whose receiver resolves to an element other than a
    repository or an aggregate (join case 4).
    """

    order_id: str = field(identifier=True)


class ReceiverCaseService(ApplicationService, part_of=Order):
    def via_repository_class(self) -> None:
        # The receiver resolves to a registered repository class (join case 1),
        # so the target is that repository's aggregate.
        OrderRepository.filter(name="widget")

    def via_event_class(self) -> None:
        # The receiver resolves to the ``OrderPlaced`` event (join case 4), so
        # the rule skips it.
        OrderPlaced.filter(name="widget")


class Address(ValueObject):
    street: str | None = field(max_length=100, default=None)
    city: str | None = field(max_length=50, default=None)


class Vendor(Aggregate):
    vendor_id: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)


class Customer(Aggregate):
    customer_id: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)
    address: Address | None = None
    vendor = _Reference(Vendor)


class CustomerRepository(Repository, part_of=Customer):
    def filter_value_object(self) -> None:
        # A value object expands into several columns, and none has the field's
        # name. No ``Index`` on the field name could serve this query, so the
        # rule leaves it out of its scalar scope.
        self._dao.filter(address="x")

    def filter_reference(self) -> None:
        # A ``Reference`` stores its foreign key in the shadow attribute
        # ``vendor_id``, whose name differs from the declared name ``vendor``. No ``Index`` on the
        # declared name could serve this query, so the rule leaves it out of its
        # scalar scope.
        self._dao.filter(vendor="v-1")

    def filter_scalar(self) -> None:
        # The positive control: a finding here shows the rule is active on this
        # domain. The skips in ``filter_value_object`` and ``filter_reference``
        # are then real exclusions.
        self._dao.filter(name="widget")


class OrderWithSuppressChecks(Aggregate, suppress_checks=["UNINDEXED_FILTER_PATH"]):
    order_id: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)


class OrderWithSuppressChecksRepository(Repository, part_of=OrderWithSuppressChecks):
    def filter_plain(self) -> None:
        self._dao.filter(name="widget")


class OrderWithRawIndex(Aggregate):
    order_id: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)


class OrderWithRawIndexModel(
    DatabaseModel,
    part_of=OrderWithRawIndex,
    indexes=[Index.from_sql("postgresql", "CREATE INDEX ix ON order (name)")],
):
    pass


class OrderWithRawIndexRepository(Repository, part_of=OrderWithRawIndex):
    def filter_plain(self) -> None:
        self._dao.filter(name="widget")


class Gauge(Aggregate, indexes=[Index("level")]):
    gauge_id: str = auto(identifier=True)
    level: str | None = field(max_length=20, default=None)
    level__in: str | None = field(max_length=20, default=None)


class GaugeRepository(Repository, part_of=Gauge):
    def filter_field_named_as_a_lookup(self) -> None:
        # The whole key names a field with no index, so the rule flags that
        # field, although ``level`` is indexed.
        self._dao.filter(level__in="high")

    def filter_lookup_on_that_field(self) -> None:
        self._dao.filter(level__in__contains="hi")

    def filter_lookup_on_the_indexed_field(self) -> None:
        self._dao.filter(level__contains="hi")
