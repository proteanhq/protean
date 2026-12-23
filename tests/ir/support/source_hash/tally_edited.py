"""``Tally`` of ``tally_plain`` with one changed comparison."""

from protean import Aggregate, invariant
from protean.exceptions import ValidationError


class Tally(Aggregate):
    total: int = 0

    @invariant.post
    def total_is_positive(self):
        if self.total <= 0:
            raise ValidationError({"total": ["must be positive"]})
