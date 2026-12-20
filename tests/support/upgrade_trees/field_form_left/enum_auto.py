from enum import Enum, auto

from protean.fields import Status


class Local(Enum):
    A = auto()


class Order:
    state = Status(Local, default=Local.A)
