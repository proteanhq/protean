from protean import Aggregate, Domain, EventHandler

domain = Domain(name="Desk")


class Note(Aggregate):
    body: str | None = None


class Mailer(EventHandler, part_of=Note, subscription_type="stream"):
    pass
