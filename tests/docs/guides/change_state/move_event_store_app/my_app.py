"""The application whose events ``test_move_event_store.py`` moves."""

from protean import Aggregate, Domain, Event, EventHandler, apply, handle

domain = Domain(name="MyApp")


class Opened(Event, part_of="Account"):
    account_id: str


class Account(Aggregate, event_sourced=True):
    is_open: bool = False

    @apply
    def opened(self, event: Opened) -> None:
        self.id = event.account_id
        self.is_open = True


class Audit(EventHandler, part_of=Account):
    @handle(Opened)
    def record(self, event: Opened) -> None:
        pass
