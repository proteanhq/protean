"""Each source except ``self`` that gives a receiver one class, and child lists in both field forms."""

from protean import Aggregate, Domain, Entity, field
from protean.fields import HasMany

d = Domain(name="shop")


class Base(Aggregate, domain=d, abstract=True):
    notes = HasMany("Note")


class Order(Base, domain=d):
    lines: list["Line"] = field(default_factory=list)


class Line(Entity, domain=d, part_of=Order):
    pass


class Note(Entity, domain=d, part_of=Order):
    pass


class Import:
    def handle(self, command, order: Order | None, quoted: "Order"):
        order.remove_lines(command.a)
        quoted.remove_lines(command.b)
        loaded = d.repository_for(Order).get(command.id)
        loaded.remove_lines(command.c)
        d.repository_for(Order).get(command.id).remove_lines(command.d)
        built = Order()
        built.remove_notes(command.e)
        stated: Order = command.order
        stated.remove_lines(command.f)
        either = Order()
        either = command.order
        either.remove_lines(command.g)
        for looped in command.orders:
            looped.remove_lines(command.h)
