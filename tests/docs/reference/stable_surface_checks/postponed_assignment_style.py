from __future__ import annotations

import datetime

from protean import Aggregate, Domain

domain = Domain(name="Ordering")


class Order(Aggregate):
    placed_at: datetime.datetime


domain.init()
