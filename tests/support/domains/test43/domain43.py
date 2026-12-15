"""A domain whose command handler adds an event-sourced and a state-based aggregate.

The memory event store commits on its own connection, so ``protean check``
reports ES_APPEND_MIXED_WITH_DATABASE_WRITE, an error. The domain sets
``[lint].level = "error"``, the loosest floor, and the check still exits 1.
"""

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Domain,
    Event,
    apply,
    current_domain,
    handle,
)
from protean.fields import Identifier, String

domain = Domain(name="TEST43")
domain.config["lint"] = {"level": "error"}


class AccountOpened(Event, part_of="Account"):
    account_id = Identifier()
    name = String(max_length=50)


class Account(Aggregate, event_sourced=True):
    name = String(max_length=50)

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.name = event.name


class Customer(Aggregate):
    name = String(max_length=50)


class OpenAccount(Command, part_of=Account):
    name = String(max_length=50)


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(OpenAccount)
    def open_account(self, command: OpenAccount) -> None:
        current_domain.repository_for(Account).add(Account(name=command.name))
        current_domain.repository_for(Customer).add(Customer(name=command.name))
