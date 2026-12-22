"""Aggregates whose invariants and validators the IR records with a hash."""

from protean import Aggregate, invariant
from protean.exceptions import ValidationError
from protean.fields import field


class Basket(Aggregate):
    total: int = 0
    lines: int = 0

    @invariant.post
    def total_is_positive(self):
        if self.total < 0:
            raise ValidationError({"total": ["must be positive"]})

    @invariant.post
    def lines_are_few(self):
        if self.lines > 10:
            raise ValidationError({"lines": ["too many"]})

    @invariant.pre
    def basket_is_open(self):
        if self.total > 1000:
            raise ValidationError({"total": ["closed"]})


class Plain(Aggregate):
    total: int = 0

    @invariant.post
    def total_is_positive(self):
        if self.total < 0:
            raise ValidationError({"total": ["must be positive"]})


class Reformatted(Aggregate):
    total: int = 0

    # fmt: off
    @invariant.post
    def total_is_positive(self):
        """Keep the total above zero."""
        # A negative total is a bug.
        if (self.total
                < 0):
            raise ValidationError({'total': ['must be positive']})
    # fmt: on


class Edited(Aggregate):
    total: int = 0

    @invariant.post
    def total_is_positive(self):
        if self.total <= 0:
            raise ValidationError({"total": ["must be positive"]})


class Coded(Aggregate):
    total: int = 0

    @invariant.post(code="TOTAL_NEGATIVE")
    def total_is_positive(self):
        if self.total < 0:
            raise ValidationError({"total": ["must be positive"]})


class ShortCode(Aggregate):
    code: str = field(max_length=5, validators=[lambda v: v.isupper()])


class LongCode(Aggregate):
    code: str = field(max_length=9, validators=[lambda v: v.isupper()])


class PairedChecks(Aggregate):
    # fmt: off
    code: str = field(validators=[lambda v: v.isupper(), lambda v: len(v) > 2])
    # fmt: on


class Derived(Plain):
    lines: int = 0
