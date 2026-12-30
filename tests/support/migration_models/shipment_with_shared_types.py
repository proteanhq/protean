from __future__ import annotations

from datetime import date, datetime

from protean import Domain

domain = Domain(name="Shop")


@domain.aggregate
class Shipment:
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
