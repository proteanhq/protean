from protean import Aggregate, Domain, Entity, Event, apply
from protean.fields import String

d = Domain(name="shop")


class Ticket(Aggregate, domain=d, event_sourced=True, reserved=["notes", "tags"]):
    title = String(max_length=20)

    @apply
    def noted(self, event: "Noted"):
        self.add_notes(Note(text=event.text))
        self.remove_notes([event.first, event.second])
        self.add_tags(event.text)

    def add_tags(self, tag):
        self.title = tag


class Note(Entity, domain=d, part_of=Ticket):
    text = String(max_length=20)


class Noted(Event, domain=d, part_of=Ticket):
    text = String(max_length=20)
