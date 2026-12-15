from __future__ import annotations

from protean import Aggregate, Domain
from protean.fields import DateTime

domain = Domain(name="Ordering")


class Order(Aggregate):
    placed_at = DateTime(required=True)


domain.init()
