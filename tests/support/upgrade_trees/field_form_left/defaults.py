from datetime import datetime
from uuid import uuid4

from protean.fields import Integer, String

PREFIX = "anon"


def make_code():
    return "X"


class Order:
    first = String(default=list)
    second = String(default=[1, 2])
    third = String(default=datetime.now)
    fourth = String(default=make_code)
    fifth = String(default=PREFIX)
    sixth = String(default=uuid4)
    seventh = String(default=set())
    count = Integer(default=-1)
