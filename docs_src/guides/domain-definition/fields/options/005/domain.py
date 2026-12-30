# --8<-- [start:full]
import random

from protean import Aggregate
from protean.domain import Domain
from protean.fields import field

domain = Domain()

dice_sides = [4, 6, 8, 10, 12, 20]


class Dice(Aggregate):
    sides: int = field(default_factory=lambda: random.choice(dice_sides))

    def throw(self):
        return random.randint(1, self.sides)


# --8<-- [end:full]

domain.init()
