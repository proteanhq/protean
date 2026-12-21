import datetime as dt  # noqa: F401

from protean import Aggregate
from protean.fields import Date


class Person(Aggregate):
    born = Date(required=True)

    def dt(self):
        return None
