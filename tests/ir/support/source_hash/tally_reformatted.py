"""``Tally`` of ``tally_plain`` with other comments, spacing and docstrings."""

from protean import Aggregate, invariant
from protean.exceptions import ValidationError


class Tally(Aggregate):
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
