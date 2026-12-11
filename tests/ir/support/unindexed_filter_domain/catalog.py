"""Method bodies for the UNINDEXED_FILTER_PATH tests of the filter-path join.

The test registers each element as a domain, the same as for
``behavioral_domain.behavior``. Each name then resolves to a registered element
FQN. The rule needs that FQN to recognize a repository query. The test attaches
indexes at registration with ``domain.register(Order, indexes=[...])``. One
aggregate then serves several index shapes. This source holds only the call
sites that the rule reads.
"""

from typing import Any

from protean.core.aggregate import BaseAggregate
from protean.core.application_service import BaseApplicationService
from protean.core.event import BaseEvent
from protean.core.repository import BaseRepository
from protean.core.value_object import BaseValueObject
from protean.fields import Identifier, Reference, String, ValueObject


class Order(BaseAggregate):
    order_id = Identifier(identifier=True)
    status = String(max_length=20)
    channel = String(max_length=20)
    region = String(max_length=20)
    name = String(max_length=50)


class Account(BaseAggregate):
    account_id = Identifier(identifier=True)
    email = String(max_length=100, unique=True)
    city = String(max_length=50)


class OrderRepository(BaseRepository):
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


class AccountRepository(BaseRepository):
    def filter_unique(self) -> None:
        # A unique constraint indexes a ``unique`` field.
        self._dao.filter(email="a@b.com")

    def filter_plain(self) -> None:
        # A field with no index: flagged.
        self._dao.filter(city="paris")


class OrderService(BaseApplicationService):
    def by_plain_field(self) -> None:
        # The receiver ``Order`` names the aggregate class (join case 2). The rule
        # parses the whole package, so the receiver resolves to the registered
        # aggregate FQN.
        Order.filter(name="widget")

    def by_variable(self, rows: Any) -> None:
        # The receiver of a plain parameter is UNKNOWN, so the rule skips it.
        # This method is the negative case for ``OrderService``.
        rows.filter(name="widget")


class OrderPlaced(BaseEvent):
    """Registered event that a filter uses as its receiver.

    The rule skips a filter whose receiver resolves to an element other than a
    repository or an aggregate (join case 4).
    """

    order_id = Identifier(identifier=True)


class ReceiverCaseService(BaseApplicationService):
    def via_repository_class(self) -> None:
        # The receiver resolves to a registered repository class (join case 1),
        # so the target is that repository's aggregate.
        OrderRepository.filter(name="widget")

    def via_event_class(self) -> None:
        # The receiver resolves to the ``OrderPlaced`` event (join case 4), so
        # the rule skips it.
        OrderPlaced.filter(name="widget")


class Address(BaseValueObject):
    street = String(max_length=100)
    city = String(max_length=50)


class Vendor(BaseAggregate):
    vendor_id = Identifier(identifier=True)
    name = String(max_length=50)


class Customer(BaseAggregate):
    customer_id = Identifier(identifier=True)
    name = String(max_length=50)
    address = ValueObject(Address)
    vendor = Reference(Vendor)


class CustomerRepository(BaseRepository):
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
