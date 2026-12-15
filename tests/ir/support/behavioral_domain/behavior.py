"""Method bodies that the tests of the fact catalog read.

The test registers these elements as a domain, so a construction such as
``Order(...)`` resolves to a registered element FQN. A call to a registered
element is what the catalog records as a construction fact. Each element's
``__module__`` and ``__qualname__`` still point at this file, and both lookups
of the element index use them. Each method has a shape that a test asserts.
"""

from typing import Any

from protean.core.aggregate import BaseAggregate
from protean.core.event import BaseEvent
from protean.core.repository import BaseRepository
from protean.core.unit_of_work import UnitOfWork
from protean.fields import Identifier, String
from protean.utils.query import Q


class OrderShipped(BaseEvent):
    order_id = Identifier(identifier=True)


class Order(BaseAggregate):
    order_id = Identifier(identifier=True)
    status = String(max_length=20)
    total = String(max_length=20)
    stock = String(max_length=20)

    def ship(self) -> None:
        current = self.total
        self.status = "shipped"
        self.raise_(OrderShipped(order_id=self.order_id))
        del current

    def reorder(self) -> "Order":
        from tests.ir.support.behavioral_domain.behavior import Order as Reordered  # noqa: PLW0406

        return Reordered(status="reordered")

    def restock(self) -> None:
        # The grammar models ``+=`` as a store, so the catalog records a write.
        self.stock += 1


class OrderRepository(BaseRepository):
    # ``dynamic`` comes first in the source and third by name, so a test can
    # tell name order from source order.
    def dynamic(self, **filters: str) -> None:
        self._dao.filter(**filters)

    def active(self) -> None:
        self._dao.filter(status="active")

    def between(self) -> None:
        # Two fields in the first query show field-name order. A second query
        # shows call-site order within one method.
        self._dao.filter(status="open", channel="web")
        self._dao.filter(reference="latest")

    def stale(self, rows: Any) -> None:
        # The receiver role of a plain parameter stays ``UNKNOWN``. This call is
        # then a ``filter`` call and no repository query.
        rows.filter(status="stale")

    def by_reference(self, reference: str) -> None:
        self._dao.find(Q(reference=reference))

    def seed(self) -> None:
        Order(order_id="1", status="new")

    def seed_dynamic(self, data: dict) -> None:
        Order(**data)

    def seed_template(self, data: dict) -> None:
        # The construction fact records no keys of the positional template
        # mapping. The keyword ``status`` is then only part of the field set.
        Order(data, status="new")

    def in_transaction(self) -> None:
        UnitOfWork().commit()
