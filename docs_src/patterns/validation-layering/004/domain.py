# --8<-- [start:discount_policy]
from protean import Aggregate, Domain, invariant
from protean.exceptions import ValidationError
from protean.fields import field

domain = Domain(name="ValidationLayeringDiscountPolicy")


class Order(Aggregate):
    # Physical range
    discount_percent: float | None = field(min_value=0.0, max_value=100.0, default=None)

    @invariant.post
    def discount_within_policy(self):
        if self.discount_percent is not None and self.discount_percent > 50.0:
            raise ValidationError({"discount_percent": ["Discount cannot exceed 50%"]})


# --8<-- [end:discount_policy]

domain.init()
