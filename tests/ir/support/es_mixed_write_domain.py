"""Domain module for the ES_APPEND_MIXED_WITH_DATABASE_WRITE tests.

The rule reads handler and subscriber method bodies through the behavioral
view. It parses this source and runs none of it, so the repository and
``process()`` calls need no database and no engine. Each test registers only the
handlers and subscribers it needs, so one domain never holds two handlers of
one command.
"""

import protean
from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Subscriber,
    current_domain,
    handle,
)
from protean.core.aggregate import apply
from protean.fields import Identifier, String
from protean.utils.globals import current_domain as globals_current_domain


class AccountOpened(Event, part_of="Account"):
    account_id = Identifier()
    name = String(max_length=50)


class LedgerOpened(Event, part_of="Ledger"):
    ledger_id = Identifier()
    name = String(max_length=50)


class Account(Aggregate, event_sourced=True):
    """Event-sourced."""

    name = String(max_length=50)

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.name = event.name


class Ledger(Aggregate, event_sourced=True):
    """A second event-sourced aggregate."""

    name = String(max_length=50)

    @apply
    def opened(self, event: LedgerOpened) -> None:
        self.name = event.name


class Customer(Aggregate):
    """State-based."""

    name = String(max_length=50)


class AccountSummary(Projection):
    account_id = Identifier(identifier=True)
    name = String(max_length=50)


class OpenAccount(Command, part_of=Account):
    account_id = Identifier()
    name = String(max_length=50)


class Deposit(Command, part_of=Account):
    account_id = Identifier()


class Withdraw(Command, part_of=Account):
    """Has no command handler in any test domain."""

    account_id = Identifier()


class RenameCustomer(Command, part_of=Customer):
    """Belongs to the state-based Customer."""

    name = String(max_length=50)


class NotRegistered:
    """A plain class that no test domain registers."""

    def __init__(self, account_id):
        self.account_id = account_id


class DepositHandler(CommandHandler, part_of=Account):
    @handle(Deposit)
    def deposit(self, command):
        pass


class RenameCustomerHandler(CommandHandler, part_of=Customer):
    """Handles RenameCustomer on the state-based Customer's stream."""

    @handle(RenameCustomer)
    def rename(self, command):
        pass


# Handlers. Each is registered ``part_of=Account``.


class InlineMixHandler(CommandHandler, part_of=Account):
    """Positive: adds Account and Customer through inline repositories."""

    @handle(OpenAccount)
    def open_account(self, command):
        account = Account(name=command.name)
        current_domain.repository_for(Account).add(account)
        current_domain.repository_for(Customer).add(Customer(name=command.name))


class InlineMixHandlerWithSuppressChecks(
    CommandHandler,
    part_of=Account,
    suppress_checks=["ES_APPEND_MIXED_WITH_DATABASE_WRITE"],
):
    """``InlineMixHandler`` with the rule suppressed on the element."""

    @handle(OpenAccount)
    def open_account(self, command):
        account = Account(name=command.name)
        current_domain.repository_for(Account).add(account)
        current_domain.repository_for(Customer).add(Customer(name=command.name))


class NamedRepositoryMixHandler(EventHandler, part_of=Account):
    """Positive: adds Account through a local name bound to its repository."""

    @handle(AccountOpened)
    def on_opened(self, event):
        repo = current_domain.repository_for(Account)
        repo.add(Account(name=event.name))
        current_domain.repository_for(Customer).add(Customer(name=event.name))


class ProjectionMixHandler(EventHandler, part_of=Account):
    """Positive: adds Account and a projection."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        summaries = current_domain.repository_for(AccountSummary)
        summaries.add(AccountSummary(account_id=event.account_id, name=event.name))


class GlobalsImportMixHandler(EventHandler, part_of=Account):
    """Positive: reaches ``current_domain`` through ``protean.utils.globals``."""

    @handle(AccountOpened)
    def on_opened(self, event):
        globals_current_domain.repository_for(Account).add(Account(name=event.name))
        globals_current_domain.repository_for(Customer).add(Customer(name=event.name))


class RepeatedWriteMixHandler(EventHandler, part_of=Account):
    """Positive: adds Account twice and Customer once."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Customer).add(Customer(name=event.name))


class SeveralWritesMixHandler(EventHandler, part_of=Account):
    """Positive: adds two event-sourced and two database-written elements."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Customer).add(Customer(name=event.name))
        current_domain.repository_for(Ledger).add(Ledger(name=event.name))
        summaries = current_domain.repository_for(AccountSummary)
        summaries.add(AccountSummary(account_id=event.account_id, name=event.name))


class MixingProjector(Projector, projector_for=AccountSummary, aggregates=[Account]):
    """Positive: a projector that adds Account and Customer."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Customer).add(Customer(name=event.name))


class MixingProcessManager(ProcessManager):
    """Positive: a process manager method that adds Account and Customer."""

    account_id = Identifier()

    @handle(AccountOpened, start=True, correlate="account_id")
    def on_opened(self, event):
        self.account_id = event.account_id
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Customer).add(Customer(name=event.name))


class ReadsCustomerHandler(EventHandler, part_of=Account):
    """Negative: reads Customer and adds Account."""

    @handle(AccountOpened)
    def on_opened(self, event):
        customer = current_domain.repository_for(Customer).get(event.account_id)
        current_domain.repository_for(Account).add(Account(name=customer.name))


class TwoEventSourcedHandler(EventHandler, part_of=Account):
    """Negative: adds two event-sourced aggregates."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Ledger).add(Ledger(name=event.name))


class HelperMixHandler(EventHandler, part_of=Account):
    """Negative: reaches the Customer repository only through a helper method."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        self._save_customer(event.name)

    def _save_customer(self, name):
        current_domain.repository_for(Customer).add(Customer(name=name))


class BranchedRepositoryHandler(EventHandler, part_of=Account):
    """Negative: ``repo`` has two reaching definitions at the ``add``."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Customer).add(Customer(name=event.name))
        if event.name:
            repo = current_domain.repository_for(Account)
        else:
            repo = current_domain.repository_for(Ledger)
        repo.add(Account(name=event.name))


class NestedFunctionMixHandler(EventHandler, part_of=Account):
    """Negative: the Customer write sits in a nested function."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))

        def save_customer():
            current_domain.repository_for(Customer).add(Customer(name=event.name))

        save_customer()


class NonElementRepositoryHandler(EventHandler, part_of=Account):
    """Negative: the second repository is for a class the domain does not register."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(dict).add({})


class CommandRepositoryHandler(EventHandler, part_of=Account):
    """Negative: the second repository is for a command, which no database stores."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Deposit).add(Deposit(account_id=event.account_id))


# Subscribers.


class ProcessesDeposit(Subscriber, stream="bank", idempotent=True):
    """Processes Deposit with no ``asynchronous`` argument."""

    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]))


class ProcessesDepositWithoutIdempotency(Subscriber, stream="bank", idempotent=False):
    """``ProcessesDeposit`` with ``idempotent=False``."""

    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]))


class ProcessesNamedDeposit(Subscriber, stream="bank", idempotent=True):
    """Processes Deposit through a local name bound to its construction."""

    def __call__(self, payload):
        cmd = Deposit(account_id=payload["id"])
        current_domain.process(cmd)


class ProcessesDepositSynchronously(Subscriber, stream="bank", idempotent=True):
    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]), asynchronous=False)


class ProcessesDepositSynchronouslyByPosition(
    Subscriber, stream="bank", idempotent=True
):
    def __call__(self, payload):
        protean.current_domain.process(Deposit(account_id=payload["id"]), False)


class ProcessesDepositWithNone(Subscriber, stream="bank", idempotent=True):
    """Passes ``asynchronous=None``, which reads ``command_processing``."""

    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]), asynchronous=None)


class ProcessesDepositTwice(Subscriber, stream="bank", idempotent=True):
    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]))
        current_domain.process(Deposit(account_id=payload["other_id"]))


class ProcessesDepositAsynchronously(Subscriber, stream="bank", idempotent=True):
    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]), asynchronous=True)


class ProcessesDepositWithFlag(Subscriber, stream="bank", idempotent=True):
    """Passes a non-literal ``asynchronous``, which the analysis cannot read."""

    def __call__(self, payload):
        current_domain.process(
            Deposit(account_id=payload["id"]), asynchronous=payload["flag"]
        )


class ProcessesDepositWithOptions(Subscriber, stream="bank", idempotent=True):
    """Passes ``**options``, which can carry ``asynchronous``."""

    def __call__(self, payload):
        options = payload["options"]
        current_domain.process(Deposit(account_id=payload["id"]), **options)


class ProcessesDepositThroughAttribute(Subscriber, stream="bank", idempotent=True):
    """Calls ``process`` on a domain held on ``self``, which the analysis does not resolve."""

    def __call__(self, payload):
        self.domain.process(Deposit(account_id=payload["id"]))


class ProcessesUnhandledCommand(Subscriber, stream="bank", idempotent=True):
    def __call__(self, payload):
        current_domain.process(Withdraw(account_id=payload["id"]))


class ProcessesCommandFromPayload(Subscriber, stream="bank", idempotent=True):
    """Negative: the command comes from a parameter, so it does not resolve."""

    def __call__(self, payload):
        current_domain.process(payload)


class ProcessesNonElement(Subscriber, stream="bank", idempotent=True):
    """Negative: the processed object is a class the domain does not register."""

    def __call__(self, payload):
        current_domain.process(NotRegistered(payload["id"]))


class ProcessesEvent(Subscriber, stream="bank", idempotent=True):
    """Negative: the processed object is an event, not a command."""

    def __call__(self, payload):
        current_domain.process(AccountOpened(account_id=payload["id"]))


class ProcessesStateBasedCommand(Subscriber, stream="bank", idempotent=True):
    """Negative: the command belongs to the state-based Customer."""

    def __call__(self, payload):
        current_domain.process(RenameCustomer(name=payload["name"]))
