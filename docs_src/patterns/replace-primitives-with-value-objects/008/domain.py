import datetime

from protean import Aggregate, Domain, ValueObject, invariant
from protean.fields import auto

domain = Domain(name="DateRangeValueObject")


# --8<-- [start:date_range]
from protean.exceptions import ValidationError


class DateRange(ValueObject):
    start_date: datetime.date
    end_date: datetime.date

    @invariant.post
    def end_must_be_after_start(self):
        if self.end_date <= self.start_date:
            raise ValidationError({"end_date": ["End date must be after start date"]})

    def contains(self, date) -> bool:
        return self.start_date <= date <= self.end_date

    def overlaps(self, other: "DateRange") -> bool:
        return self.start_date <= other.end_date and other.start_date <= self.end_date

    def duration_days(self) -> int:
        return (self.end_date - self.start_date).days


class Campaign(Aggregate):
    campaign_id: str = auto(identifier=True)
    name: str
    active_period: DateRange

    def is_active_on(self, date) -> bool:
        return self.active_period.contains(date)


# --8<-- [end:date_range]

domain.init()
