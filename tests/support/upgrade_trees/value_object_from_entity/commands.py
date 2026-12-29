from catalog import LineItem, Product, d

from protean import Command
from protean.fields import List, ValueObjectFromEntity


class AddLines(Command, domain=d, part_of=Product):
    lines = List(content_type=ValueObjectFromEntity(LineItem))
