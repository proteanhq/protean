"""Aggregates that inherit the ``reserved`` option, or a method with the name of a helper."""

from protean import Aggregate, Domain

d = Domain(name="shop")


class Base(Aggregate, domain=d, abstract=True, reserved=("notes", "tags")):
    def add_tags(self, tag):
        return tag


class Ticket(Base, domain=d):
    def change(self, event):
        self.add_notes(event.note)
        self.add_tags(event.tag)
        first = event.first
        self.remove_notes([first, event.second, first])
