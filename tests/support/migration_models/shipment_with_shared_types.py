from __future__ import annotations

from datetime import date, datetime

from protean import Aggregate, Domain

domain = Domain(name="Shop")


class Shipment(Aggregate):
    starts_at: Moment | None = None
    due_on: Day | None = None
    quantity: Count | None = None
    weight: Weight | None = None
    express: Flag | None = None


type Moment = datetime
type Day = date
type Count = int
type Weight = float
type Flag = bool
