from shop import Item, Order, domain

from protean.fields import List, ValueObjectFromEntity


@domain.command(part_of=Order)
class Place:
    items = List(content_type=ValueObjectFromEntity(Item))
