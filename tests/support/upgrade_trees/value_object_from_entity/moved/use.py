from names import Line, Order, d

from protean import Command
from protean.fields import ValueObjectFromEntity


class AddLine(Command, domain=d, part_of=Order):
    line = ValueObjectFromEntity(Line, required=True)
