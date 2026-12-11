from __future__ import annotations

from protean import Domain
from protean.fields import DateTime

domain = Domain(name="Ordering")


@domain.aggregate
class Order:
    placed_at = DateTime(required=True)
