from protean import Domain
from protean.fields import *

domain = Domain()


class Order:
    named = True


def register():
    domain.aggregate(Order)
