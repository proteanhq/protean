"""Domain module for the ES_APPEND_MIXED_WITH_DATABASE_WRITE tests.

The rule reads handler and subscriber method bodies through the behavioral
view. It parses this source and runs none of it, so the repository and
``process()`` calls need no database and no engine. Each test registers only the
handlers and subscribers it needs, so one domain never holds two handlers of
one command.
"""

import protean
from protean import current_domain, handle
from protean.core.aggregate import BaseAggregate, apply
from protean.core.command import BaseCommand
from protean.core.command_handler import BaseCommandHandler
from protean.core.event import BaseEvent
from protean.core.event_handler import BaseEventHandler
from protean.core.process_manager import BaseProcessManager
from protean.core.projection import BaseProjection
from protean.core.projector import BaseProjector
from protean.core.subscriber import BaseSubscriber
from protean.fields import Identifier, String
from protean.utils.globals import current_domain as globals_current_domain


class AccountOpened(BaseEvent):
    account_id = Identifier()
    name = String(max_length=50)


class LedgerOpened(BaseEvent):
    ledger_id = Identifier()
    name = String(max_length=50)


class Account(BaseAggregate):
    """Event-sourced. The tests register it with ``event_sourced=True``."""

    name = String(max_length=50)

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.name = event.name


class Ledger(BaseAggregate):
    """A second event-sourced aggregate."""

    name = String(max_length=50)

    @apply
    def opened(self, event: LedgerOpened) -> None:
        self.name = event.name


class Customer(BaseAggregate):
    """State-based."""

    name = String(max_length=50)


class AccountSummary(BaseProjection):
    account_id = Identifier(identifier=True)
    name = String(max_length=50)


class OpenAccount(BaseCommand):
    account_id = Identifier()
    name = String(max_length=50)


class Deposit(BaseCommand):
    account_id = Identifier()


class Withdraw(BaseCommand):
    """Has no command handler in any test domain."""

    account_id = Identifier()


class RenameCustomer(BaseCommand):
    """Belongs to the state-based Customer."""

    name = String(max_length=50)


class NotRegistered:
    """A plain class that no test domain registers."""

    def __init__(self, account_id):
        self.account_id = account_id


class DepositHandler(BaseCommandHandler):
    @handle(Deposit)
    def deposit(self, command):
        pass


class RenameCustomerHandler(BaseCommandHandler):
    """Handles RenameCustomer on the state-based Customer's stream."""

    @handle(RenameCustomer)
    def rename(self, command):
        pass


# Handlers. Each is registered ``part_of=Account``.


class InlineMixHandler(BaseCommandHandler):
    """Positive: adds Account and Customer through inline repositories."""

    @handle(OpenAccount)
    def open_account(self, command):
        account = Account(name=command.name)
        current_domain.repository_for(Account).add(account)
        current_domain.repository_for(Customer).add(Customer(name=command.name))


class NamedRepositoryMixHandler(BaseEventHandler):
    """Positive: adds Account through a local name bound to its repository."""

    @handle(AccountOpened)
    def on_opened(self, event):
        repo = current_domain.repository_for(Account)
        repo.add(Account(name=event.name))
        current_domain.repository_for(Customer).add(Customer(name=event.name))


class ProjectionMixHandler(BaseEventHandler):
    """Positive: adds Account and a projection."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        summaries = current_domain.repository_for(AccountSummary)
        summaries.add(AccountSummary(account_id=event.account_id, name=event.name))


class GlobalsImportMixHandler(BaseEventHandler):
    """Positive: reaches ``current_domain`` through ``protean.utils.globals``."""

    @handle(AccountOpened)
    def on_opened(self, event):
        globals_current_domain.repository_for(Account).add(Account(name=event.name))
        globals_current_domain.repository_for(Customer).add(Customer(name=event.name))


class RepeatedWriteMixHandler(BaseEventHandler):
    """Positive: adds Account twice and Customer once."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Customer).add(Customer(name=event.name))


class SeveralWritesMixHandler(BaseEventHandler):
    """Positive: adds two event-sourced and two database-written elements."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Customer).add(Customer(name=event.name))
        current_domain.repository_for(Ledger).add(Ledger(name=event.name))
        summaries = current_domain.repository_for(AccountSummary)
        summaries.add(AccountSummary(account_id=event.account_id, name=event.name))


class MixingProjector(BaseProjector):
    """Positive: a projector that adds Account and Customer."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Customer).add(Customer(name=event.name))


class MixingProcessManager(BaseProcessManager):
    """Positive: a process manager method that adds Account and Customer."""

    account_id = Identifier()

    @handle(AccountOpened, start=True, correlate="account_id")
    def on_opened(self, event):
        self.account_id = event.account_id
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Customer).add(Customer(name=event.name))


class ReadsCustomerHandler(BaseEventHandler):
    """Negative: reads Customer and adds Account."""

    @handle(AccountOpened)
    def on_opened(self, event):
        customer = current_domain.repository_for(Customer).get(event.account_id)
        current_domain.repository_for(Account).add(Account(name=customer.name))


class TwoEventSourcedHandler(BaseEventHandler):
    """Negative: adds two event-sourced aggregates."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Ledger).add(Ledger(name=event.name))


class HelperMixHandler(BaseEventHandler):
    """Negative: reaches the Customer repository only through a helper method."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        self._save_customer(event.name)

    def _save_customer(self, name):
        current_domain.repository_for(Customer).add(Customer(name=name))


class BranchedRepositoryHandler(BaseEventHandler):
    """Negative: ``repo`` has two reaching definitions at the ``add``."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Customer).add(Customer(name=event.name))
        if event.name:
            repo = current_domain.repository_for(Account)
        else:
            repo = current_domain.repository_for(Ledger)
        repo.add(Account(name=event.name))


class NestedFunctionMixHandler(BaseEventHandler):
    """Negative: the Customer write sits in a nested function."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))

        def save_customer():
            current_domain.repository_for(Customer).add(Customer(name=event.name))

        save_customer()


class NonElementRepositoryHandler(BaseEventHandler):
    """Negative: the second repository is for a class the domain does not register."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(dict).add({})


class CommandRepositoryHandler(BaseEventHandler):
    """Negative: the second repository is for a command, which no database stores."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Deposit).add(Deposit(account_id=event.account_id))


# Subscribers. A test registers each with ``stream=`` and, where it says so,
# ``idempotent=True``.


class ProcessesDeposit(BaseSubscriber):
    """Processes Deposit with no ``asynchronous`` argument."""

    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]))


class ProcessesNamedDeposit(BaseSubscriber):
    """Processes Deposit through a local name bound to its construction."""

    def __call__(self, payload):
        cmd = Deposit(account_id=payload["id"])
        current_domain.process(cmd)


class ProcessesDepositSynchronously(BaseSubscriber):
    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]), asynchronous=False)


class ProcessesDepositSynchronouslyByPosition(BaseSubscriber):
    def __call__(self, payload):
        protean.current_domain.process(Deposit(account_id=payload["id"]), False)


class ProcessesDepositWithNone(BaseSubscriber):
    """Passes ``asynchronous=None``, which reads ``command_processing``."""

    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]), asynchronous=None)


class ProcessesDepositTwice(BaseSubscriber):
    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]))
        current_domain.process(Deposit(account_id=payload["other_id"]))


class ProcessesDepositAsynchronously(BaseSubscriber):
    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]), asynchronous=True)


class ProcessesDepositWithFlag(BaseSubscriber):
    """Passes a non-literal ``asynchronous``, which the analysis cannot read."""

    def __call__(self, payload):
        current_domain.process(
            Deposit(account_id=payload["id"]), asynchronous=payload["flag"]
        )


class ProcessesDepositWithOptions(BaseSubscriber):
    """Passes ``**options``, which can carry ``asynchronous``."""

    def __call__(self, payload):
        options = payload["options"]
        current_domain.process(Deposit(account_id=payload["id"]), **options)


class ProcessesDepositThroughAttribute(BaseSubscriber):
    """Calls ``process`` on a domain held on ``self``, which the analysis does not resolve."""

    def __call__(self, payload):
        self.domain.process(Deposit(account_id=payload["id"]))


class ProcessesUnhandledCommand(BaseSubscriber):
    def __call__(self, payload):
        current_domain.process(Withdraw(account_id=payload["id"]))


class ProcessesCommandFromPayload(BaseSubscriber):
    """Negative: the command comes from a parameter, so it does not resolve."""

    def __call__(self, payload):
        current_domain.process(payload)


class ProcessesNonElement(BaseSubscriber):
    """Negative: the processed object is a class the domain does not register."""

    def __call__(self, payload):
        current_domain.process(NotRegistered(payload["id"]))


class ProcessesEvent(BaseSubscriber):
    """Negative: the processed object is an event, not a command."""

    def __call__(self, payload):
        current_domain.process(AccountOpened(account_id=payload["id"]))


class ProcessesStateBasedCommand(BaseSubscriber):
    """Negative: the command belongs to the state-based Customer."""

    def __call__(self, payload):
        current_domain.process(RenameCustomer(name=payload["name"]))
