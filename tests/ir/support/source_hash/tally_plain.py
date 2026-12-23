"""``Tally``, loaded by the checksum test under one module name with its variants."""

from protean import Aggregate, invariant
from protean.exceptions import ValidationError


class Tally(Aggregate):
    total: int = 0

    @invariant.post
    def total_is_positive(self):
        if self.total < 0:
            raise ValidationError({"total": ["must be positive"]})
