"""Domain module for the ES_APPEND_MIXED_WITH_DATABASE_WRITE tests.

The rule reads handler and subscriber method bodies through the behavioral
view. It parses this source and runs none of it, so the repository and
``process()`` calls need no database and no engine. Each test registers only the
handlers and subscribers it needs, so one domain never holds two handlers of
one command.
"""

import contextlib
from contextlib import suppress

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
from protean.fields import auto, field
from protean.utils.globals import current_domain as globals_current_domain


class AccountOpened(Event, part_of="Account"):
    account_id: str | None = None
    name: str | None = field(max_length=50, default=None)


class LedgerOpened(Event, part_of="Ledger"):
    ledger_id: str | None = None
    name: str | None = field(max_length=50, default=None)


class Account(Aggregate, event_sourced=True):
    name: str | None = field(max_length=50, default=None)

    @apply
    def opened(self, event: AccountOpened) -> None:
        self.name = event.name


class Ledger(Aggregate, event_sourced=True):
    """A second event-sourced aggregate."""

    name: str | None = field(max_length=50, default=None)

    @apply
    def opened(self, event: LedgerOpened) -> None:
        self.name = event.name


class Customer(Aggregate):
    """State-based."""

    name: str | None = field(max_length=50, default=None)


class AccountSummary(Projection):
    account_id: str = auto(identifier=True)
    name: str | None = field(max_length=50, default=None)


class OpenAccount(Command, part_of=Account):
    account_id: str | None = None
    name: str | None = field(max_length=50, default=None)


class Deposit(Command, part_of=Account):
    account_id: str | None = None


class Withdraw(Command, part_of=Account):
    """Has no command handler in any test domain."""

    account_id: str | None = None


class RenameCustomer(Command, part_of=Customer):
    """Belongs to the state-based Customer."""

    name: str | None = field(max_length=50, default=None)


class NotRegistered:
    """A plain class that no test domain registers."""

    def __init__(self, account_id):
        self.account_id = account_id


class SomeError(Exception):
    """An exception the parsed handler shapes raise and catch."""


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


class ComprehensionIterableMixHandler(EventHandler, part_of=Account):
    """Positive: adds Customer in the outermost iterable of a comprehension."""

    @handle(AccountOpened)
    def on_opened(self, event):
        accounts = current_domain.repository_for(Account)
        customers = current_domain.repository_for(Customer)
        accounts.add(Account(name=event.name))
        return [str(added) for added in [customers.add(Customer(name=event.name))]]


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

    account_id: str | None = None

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


class ReboundRepositoryHandler(EventHandler, part_of=Account):
    """Negative: a walrus rebinds ``repo`` in the expression that calls ``add``."""

    @handle(AccountOpened)
    def on_opened(self, event):
        repo = current_domain.repository_for(Customer)
        current_domain.repository_for(Account).add(Account(name=event.name))
        return (repo := current_domain.repository_for(Ledger)) and repo.add(
            Ledger(name=event.name)
        )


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


class ExclusiveBranchesHandler(EventHandler, part_of=Account):
    """Negative: ``if`` and ``else`` add different kinds on exclusive runs."""

    @handle(AccountOpened)
    def on_opened(self, event):
        if event.name:
            current_domain.repository_for(Account).add(Account(name=event.name))
        else:
            current_domain.repository_for(Customer).add(Customer(name=event.name))


class ExclusiveElifHandler(EventHandler, part_of=Account):
    """Negative: ``if`` and ``elif`` add different kinds on exclusive runs."""

    @handle(AccountOpened)
    def on_opened(self, event):
        if event.name == "account":
            current_domain.repository_for(Account).add(Account(name=event.name))
        elif event.name == "customer":
            current_domain.repository_for(Customer).add(Customer(name=event.name))


class ExclusiveMatchCasesHandler(EventHandler, part_of=Account):
    """Negative: two ``case`` bodies add different kinds on exclusive runs."""

    @handle(AccountOpened)
    def on_opened(self, event):
        match event.name:
            case "account":
                current_domain.repository_for(Account).add(Account(name=event.name))
            case "customer":
                current_domain.repository_for(Customer).add(Customer(name=event.name))


class ConditionalExpressionHandler(EventHandler, part_of=Account):
    """Negative: a conditional expression evaluates only one write."""

    @handle(AccountOpened)
    def on_opened(self, event):
        (
            current_domain.repository_for(Account).add(Account(name=event.name))
            if event.name
            else current_domain.repository_for(Customer).add(Customer(name=event.name))
        )


class EarlyReturnHandler(EventHandler, part_of=Account):
    """Negative: the Account branch returns before the Customer write."""

    @handle(AccountOpened)
    def on_opened(self, event):
        if event.name:
            current_domain.repository_for(Account).add(Account(name=event.name))
            return
        current_domain.repository_for(Customer).add(Customer(name=event.name))


class RaiseAfterMixHandler(EventHandler, part_of=Account):
    """Negative: the only run with both writes raises."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Account).add(Account(name=event.name))
        if event.name:
            current_domain.repository_for(Customer).add(Customer(name=event.name))
            raise SomeError


class ReraisedMixHandler(EventHandler, part_of=Account):
    """Negative: the caught run adds Customer and re-raises."""

    @handle(AccountOpened)
    def on_opened(self, event):
        try:
            current_domain.repository_for(Account).add(Account(name=event.name))
        except SomeError:
            current_domain.repository_for(Customer).add(Customer(name=event.name))
            raise


class FinallyCallBeforeLaterWriteHandler(EventHandler, part_of=Account):
    """Negative: a call in ``finally`` does not merge the return and normal paths."""

    @handle(AccountOpened)
    def on_opened(self, event):
        try:
            if event.name:
                current_domain.repository_for(Account).add(Account(name=event.name))
                return
        finally:
            event.name.strip()
        current_domain.repository_for(Customer).add(Customer(name=event.name))


class LoopReturnsHandler(EventHandler, part_of=Account):
    """Negative: every non-empty loop path returns after one kind of write."""

    @handle(AccountOpened)
    def on_opened(self, event):
        for name in event.name:
            if name:
                current_domain.repository_for(Account).add(Account(name=name))
                return
            current_domain.repository_for(Customer).add(Customer(name=name))
            return


class WriteAfterBranchHandler(EventHandler, part_of=Account):
    """Positive: Customer is also written after the Account branch."""

    @handle(AccountOpened)
    def on_opened(self, event):
        if event.name:
            current_domain.repository_for(Account).add(Account(name=event.name))
        current_domain.repository_for(Customer).add(Customer(name=event.name))


class BranchAfterWriteHandler(EventHandler, part_of=Account):
    """Positive: Customer is written before the Account branch."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Customer).add(Customer(name=event.name))
        if event.name:
            current_domain.repository_for(Account).add(Account(name=event.name))


class LoopMixHandler(EventHandler, part_of=Account):
    """Positive: writes in exclusive loop branches can share later iterations."""

    @handle(AccountOpened)
    def on_opened(self, event):
        for name in event.name:
            if name:
                current_domain.repository_for(Account).add(Account(name=name))
            else:
                current_domain.repository_for(Customer).add(Customer(name=name))


class CaughtExceptionMixHandler(EventHandler, part_of=Account):
    """Positive: the handler adds Account after the Customer write raises."""

    @handle(AccountOpened)
    def on_opened(self, event):
        try:
            current_domain.repository_for(Customer).add(Customer(name=event.name))
        except SomeError:
            current_domain.repository_for(Account).add(Account(name=event.name))


class FinallyMixHandler(EventHandler, part_of=Account):
    """Positive: ``finally`` adds Customer on the returned Account path."""

    @handle(AccountOpened)
    def on_opened(self, event):
        try:
            current_domain.repository_for(Account).add(Account(name=event.name))
            return
        finally:
            current_domain.repository_for(Customer).add(Customer(name=event.name))


class SequentialOppositeConditionsHandler(EventHandler, part_of=Account):
    """Positive: opposite tests are independent when conditions are not evaluated."""

    @handle(AccountOpened)
    def on_opened(self, event):
        if event.name:
            current_domain.repository_for(Account).add(Account(name=event.name))
        if not event.name:
            current_domain.repository_for(Customer).add(Customer(name=event.name))


class ExceptStarMixHandler(EventHandler, part_of=Account):
    """Positive: several ``except*`` handlers can run in written order."""

    @handle(AccountOpened)
    def on_opened(self, event):
        try:
            raise SomeError
        except* ValueError:
            current_domain.repository_for(Account).add(Account(name=event.name))
        except* TypeError:
            current_domain.repository_for(Customer).add(Customer(name=event.name))


class ParticipatingWritesHandler(EventHandler, part_of=Account):
    """Positive: Ledger does not participate in the Account and Customer pair."""

    @handle(AccountOpened)
    def on_opened(self, event):
        if event.name:
            current_domain.repository_for(Account).add(Account(name=event.name))
            current_domain.repository_for(Customer).add(Customer(name=event.name))
        else:
            current_domain.repository_for(Ledger).add(Ledger(name=event.name))


class NonCallExceptionMixHandler(EventHandler, part_of=Account):
    """Positive: a subscript raises after the database write."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Customer).add(Customer(name=event.name))
        try:
            event.payload["name"]
        except SomeError:
            current_domain.repository_for(Account).add(Account(name=event.name))


class DeletedNameMixHandler(EventHandler, part_of=Account):
    """Positive: deleting an unbound name raises after the database write."""

    @handle(AccountOpened)
    def on_opened(self, event):
        if event.name:
            cache = event.name
        current_domain.repository_for(Customer).add(Customer(name=event.name))
        try:
            del cache
        except UnboundLocalError:
            current_domain.repository_for(Account).add(Account(name=event.name))


class ExceptStarReraiseMixHandler(EventHandler, part_of=Account):
    """Positive: a raising ``except*`` handler still reaches later handlers."""

    @handle(AccountOpened)
    def on_opened(self, event):
        try:
            try:
                raise SomeError
            except* ValueError:
                current_domain.repository_for(Account).add(Account(name=event.name))
                raise
            except* TypeError:
                current_domain.repository_for(Customer).add(Customer(name=event.name))
        except BaseException:
            pass


class FailedMatchGuardMixHandler(EventHandler, part_of=Account):
    """Positive: a failed guard writes before a later case body."""

    @handle(AccountOpened)
    def on_opened(self, event):
        match event.name:
            case "account" if current_domain.repository_for(Account).add(
                Account(name=event.name)
            ):
                pass
            case _:
                current_domain.repository_for(Customer).add(Customer(name=event.name))


class AssertMessageDoesNotMixHandler(EventHandler, part_of=Account):
    """Negative: an assertion message runs only on the exception path."""

    @handle(AccountOpened)
    def on_opened(self, event):
        current_domain.repository_for(Customer).add(Customer(name=event.name))
        assert event.name, current_domain.repository_for(Account).add(
            Account(name=event.name)
        )


class BareExceptHandler(EventHandler, part_of=Account):
    """Negative: the inner bare handler stops the exception."""

    @handle(AccountOpened)
    def on_opened(self, event):
        try:
            try:
                current_domain.repository_for(Account).add(Account(name=event.name))
            except:  # noqa: E722
                return
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name=event.name))


class AugmentedAssignmentMixHandler(EventHandler, part_of=Account):
    """Positive: ``count += 1`` raises between the two writes."""

    @handle(AccountOpened)
    def on_opened(self, event):
        count = event.name
        current_domain.repository_for(Customer).add(Customer(name=event.name))
        try:
            count += 1
        except TypeError:
            current_domain.repository_for(Account).add(Account(name=event.name))


class HandlerTypeMixHandler(EventHandler, part_of=Account):
    """Positive: the second handler runs after the first type adds Customer."""

    @handle(AccountOpened)
    def on_opened(self, event):
        try:
            event.name.strip()
        except (
            current_domain.repository_for(Customer).add(Customer(name=event.name)),
            ValueError,
        )[1]:
            pass
        except TypeError:
            current_domain.repository_for(Account).add(Account(name=event.name))


class SuppressMixHandler(EventHandler, part_of=Account):
    """Positive: ``suppress`` stops the exception between the two writes."""

    @handle(AccountOpened)
    def on_opened(self, event):
        with suppress(ValueError):
            current_domain.repository_for(Customer).add(Customer(name=event.name))
            raise ValueError
        current_domain.repository_for(Account).add(Account(name=event.name))


class FlowCoverageHandler(EventHandler, part_of=Account):
    """Additional parsed shapes for the repository-write pair query."""

    @handle(AccountOpened)
    def on_opened(self, event):
        pass

    def boolean_operands(self, flag):
        """Positive: both operands of a short-circuit expression can run."""
        flag and current_domain.repository_for(Account).add(Account(name="a"))
        flag and current_domain.repository_for(Customer).add(Customer(name="c"))
        return flag and (
            current_domain.repository_for(Account).add(Account(name="a"))
            and current_domain.repository_for(Customer).add(Customer(name="c"))
        )

    def break_skips_later_write(self, flag):
        """Negative: every non-empty loop path breaks before another iteration."""
        for name in flag:
            if name:
                current_domain.repository_for(Account).add(Account(name=name))
                break
            current_domain.repository_for(Customer).add(Customer(name=name))
            break

    def while_else_writes(self, flag):
        """Positive: normal loop exhaustion runs the database-writing else."""
        while flag:
            current_domain.repository_for(Account).add(Account(name="a"))
            if flag == "stop":
                break
        else:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def return_from_finally(self, flag):
        """Positive: a return in finally turns an exception into a normal exit."""
        try:
            current_domain.repository_for(Account).add(Account(name="a"))
            raise SomeError
        finally:
            current_domain.repository_for(Customer).add(Customer(name="c"))
            return flag  # noqa: B012 - the query must model this deliberate override

    def with_writes(self, flag):
        """Positive: a with body is a plain block."""
        with flag:
            current_domain.repository_for(Account).add(Account(name="a"))
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def comprehension_writes(self, flag):
        """Positive: a comprehension condition and element can both run."""
        return [
            current_domain.repository_for(Account).add(Account(name=name))
            for name in flag
            if current_domain.repository_for(Customer).add(Customer(name=name))
        ]

    def nested_comprehension_writes(self, flag):
        """Positive: nested generators and a dict element share one run."""
        return {
            current_domain.repository_for(Account).add(Account(name=name)): (
                current_domain.repository_for(Customer).add(Customer(name=other))
            )
            for name in flag
            for other in name
        }

    def guarded_match_writes(self, flag):
        """Positive: a case body can run after its guarded database write."""
        match flag:
            case str() if current_domain.repository_for(Customer).add(
                Customer(name=flag)
            ):
                current_domain.repository_for(Account).add(Account(name=flag))

    def try_else_writes(self, flag):
        """Positive: the else block runs after the event-sourced try body."""
        try:
            current_domain.repository_for(Account).add(Account(name="a"))
        except SomeError:
            pass
        else:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def continue_pairs_across_iterations(self, flag):
        """Positive: a continue feeds the next iteration's other write."""
        for name in flag:
            if name:
                current_domain.repository_for(Account).add(Account(name=name))
                continue
            current_domain.repository_for(Customer).add(Customer(name=name))

    def finally_preserves_break(self, flag):
        """Positive: finally adds Customer before the Account break exits."""
        for name in flag:
            try:
                current_domain.repository_for(Account).add(Account(name=name))
                break
            finally:
                current_domain.repository_for(Customer).add(Customer(name=name))

    def call_after_write(self, flag):
        """Positive: a later plain call can enter the mixed exception handler."""
        try:
            current_domain.repository_for(Customer).add(Customer(name="c"))
            flag.strip()
        except SomeError:
            current_domain.repository_for(Account).add(Account(name="a"))

    def raise_after_both(self, flag):
        """Negative: an unconditional raise leaves no normal mixed run."""
        current_domain.repository_for(Account).add(Account(name="a"))
        current_domain.repository_for(Customer).add(Customer(name="c"))
        raise SomeError

    def dead_write(self, flag):
        """Negative: a write after a return is unreachable."""
        current_domain.repository_for(Account).add(Account(name="a"))
        return flag
        current_domain.repository_for(Customer).add(Customer(name="c"))

    def same_line_writes(self, flag):
        """Positive: source columns distinguish two writes on one line."""
        accounts = current_domain.repository_for(Account)
        customers = current_domain.repository_for(Customer)
        (accounts.add(Account()), customers.add(Customer()))

    def assignment_writes(self, flag):
        """Positive: calls in assignment forms retain evaluation order."""
        account = current_domain.repository_for(Account).add(Account(name="a"))
        account: object = current_domain.repository_for(Account).add(account)
        flag += current_domain.repository_for(Customer).add(Customer(name="c"))
        del flag[current_domain.repository_for(Account).add(Account(name="a"))]
        assert current_domain.repository_for(Customer).add(Customer(name="c")), (
            current_domain.repository_for(Account).add(Account(name="a"))
        )

    def annotation_write_is_skipped(self, flag):
        """Negative: Python does not evaluate a local variable annotation."""
        account: current_domain.repository_for(Customer).add(Customer(name="c")) = (
            Account(name="a")
        )
        current_domain.repository_for(Account).add(account)

    def dictionary_writes(self, flag):
        """Positive: dictionary keys and values are evaluated in order."""
        return {
            current_domain.repository_for(Account).add(Account(name="a")): (
                current_domain.repository_for(Customer).add(Customer(name="c"))
            )
        }

    def walrus_writes(self, flag):
        """Positive: a named expression evaluates its value."""
        return (
            (_ := current_domain.repository_for(Account).add(Account(name="a"))),
            current_domain.repository_for(Customer).add(Customer(name="c")),
        )

    def assert_without_message(self, flag):
        """Positive: a message-less assert falls through to the next write."""
        assert current_domain.repository_for(Account).add(Account(name="a"))
        current_domain.repository_for(Customer).add(Customer(name="c"))

    def exceptionless_try(self, flag):
        """Negative: no call or raise in the try body can enter its handler."""
        try:
            pass
        except SomeError:
            current_domain.repository_for(Customer).add(Customer(name="c"))
        current_domain.repository_for(Account).add(Account(name="a"))

    def comparison_writes(self, flag):
        """Positive: both comparators of a chained comparison can run."""
        return (
            current_domain.repository_for(Account).add(Account(name="a"))
            < flag
            < current_domain.repository_for(Customer).add(Customer(name="c"))
        )

    def lambda_write_is_skipped(self, flag):
        """Negative: the query does not enter a nested lambda."""
        current_domain.repository_for(Account).add(Account(name="a"))
        return lambda: current_domain.repository_for(Customer).add(Customer(name="c"))

    def sibling_handlers_stay_exclusive(self, flag):
        """Negative: sibling except handlers start from the same body exits."""
        try:
            flag.strip()
        except ValueError:
            current_domain.repository_for(Account).add(Account(name="a"))
        except TypeError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def match_can_skip_all_cases(self, flag):
        """Positive: a later write shares the no-case path."""
        current_domain.repository_for(Account).add(Account(name="a"))
        match flag:
            case 1:
                raise SomeError
        current_domain.repository_for(Customer).add(Customer(name="c"))

    def except_star_starts_with_try_write(self, flag):
        """Positive: an except* handler starts after the try body's write."""
        try:
            current_domain.repository_for(Customer).add(Customer(name="c"))
        except* ValueError:
            current_domain.repository_for(Account).add(Account(name="a"))

    def except_star_reraise_escapes(self, flag):
        """Negative: later except* handlers preserve an earlier re-raise."""
        try:
            raise SomeError
        except* ValueError:
            current_domain.repository_for(Account).add(Account(name="a"))
            raise
        except* TypeError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def return_from_loop(self, flag):
        """Positive: a return inside a loop is a normal method exit."""
        current_domain.repository_for(Customer).add(Customer(name="c"))
        for name in flag:
            current_domain.repository_for(Account).add(Account(name=name))
            return name

    def exception_through_finally(self, flag):
        """Negative: finally preserves an exception with both writes."""
        current_domain.repository_for(Account).add(Account(name="a"))
        try:
            current_domain.repository_for(Customer).add(Customer(name="c"))
            raise SomeError
        finally:
            pass

    def break_through_finally(self, flag):
        """Negative: a break through finally cannot join a returned path."""
        for name in flag:
            try:
                if name:
                    current_domain.repository_for(Account).add(Account(name=name))
                    break
            finally:
                pass
            current_domain.repository_for(Customer).add(Customer(name=name))
            return name

    def loop_body_exception(self, flag):
        """Positive: an exception from a loop body reaches its handler."""
        try:
            for name in flag:
                current_domain.repository_for(Customer).add(Customer(name=name))
        except SomeError:
            current_domain.repository_for(Account).add(Account(name="a"))

    def with_context_exception(self, flag):
        """Positive: an exception from a with context reaches its handler."""
        try:
            with current_domain.repository_for(Customer).add(Customer(name="c")):
                pass
        except SomeError:
            current_domain.repository_for(Account).add(Account(name="a"))

    def if_test_exception(self, flag):
        """Positive: an exception from an if test reaches its handler."""
        try:
            if current_domain.repository_for(Customer).add(Customer(name="c")):
                pass
        except SomeError:
            current_domain.repository_for(Account).add(Account(name="a"))

    def handler_type_exception(self, flag):
        """Positive: an exception from a handler type reaches an outer handler."""
        try:
            try:
                flag.strip()
            except current_domain.repository_for(Customer).add(Customer(name="c")):
                pass
        except SomeError:
            current_domain.repository_for(Account).add(Account(name="a"))

    def bare_handler_reraises(self, flag):
        """Positive: a bare handler's own exception reaches the outer handler."""
        try:
            try:
                current_domain.repository_for(Account).add(Account(name="a"))
            except:  # noqa: TRY203
                raise
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def named_handler_misses(self, flag):
        """Positive: a named handler does not stop every exception."""
        try:
            try:
                current_domain.repository_for(Account).add(Account(name="a"))
            except KeyError:
                return
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def handler_type_raises_before_bare_handler(self, flag):
        """Positive: a sibling bare handler does not catch a handler type's exception."""
        try:
            try:
                current_domain.repository_for(Account).add(Account(name="a"))
            except flag():
                return
            except:  # noqa: E722
                return
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def else_raises_after_bare_handler(self, flag):
        """Positive: a bare handler does not cover its ``else`` block."""
        try:
            try:
                pass
            except:  # noqa: E722
                return
            else:
                current_domain.repository_for(Account).add(Account(name="a"))
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def base_exception_handler_misses(self, flag):
        """Positive: only a bare handler counts as catching every exception."""
        try:
            try:
                current_domain.repository_for(Account).add(Account(name="a"))
            except BaseException:
                return
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def bare_handler_writes(self, flag):
        """Positive: a bare handler's write joins the write that raised."""
        try:
            current_domain.repository_for(Account).add(Account(name="a"))
        except:  # noqa: E722
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def bare_handler_with_finally(self, flag):
        """Negative: ``finally`` does not let a caught exception out."""
        try:
            try:
                current_domain.repository_for(Account).add(Account(name="a"))
            except:  # noqa: E722
                return
            finally:
                pass
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def bare_handler_with_else(self, flag):
        """Negative: an ``else`` that cannot raise lets no exception out."""
        try:
            try:
                current_domain.repository_for(Account).add(Account(name="a"))
            except:  # noqa: E722
                return
            else:
                pass
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def augmented_assignment_exception(self, flag):
        """Positive: an augmented assignment to a name can raise."""
        try:
            try:
                current_domain.repository_for(Account).add(Account(name="a"))
            except:  # noqa: E722
                return
            count = 0
            count += 1
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def nested_function_exception(self, flag):
        """Positive: a nested function's decorator can raise."""
        try:
            try:
                current_domain.repository_for(Account).add(Account(name="a"))
            except:  # noqa: E722
                return

            @flag
            def nested():
                pass

        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def nested_class_exception(self, flag):
        """Positive: a nested class body can raise."""
        try:
            try:
                current_domain.repository_for(Account).add(Account(name="a"))
            except:  # noqa: E722
                return

            class Nested:
                int("x")

        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def lambda_default_exception(self, flag):
        """Positive: a lambda default can raise."""
        try:
            try:
                current_domain.repository_for(Account).add(Account(name="a"))
            except:  # noqa: E722
                return
            return lambda value=flag.default: value
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def match_pattern_exception(self, flag):
        """Positive: matching a pattern can raise."""
        try:
            try:
                current_domain.repository_for(Account).add(Account(name="a"))
            except:  # noqa: E722
                return
            match 1:
                case flag.value:
                    pass
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def with_exit_exception(self, flag):
        """Positive: a context manager's exit can raise after its body."""
        try:
            with flag:
                try:
                    current_domain.repository_for(Account).add(Account(name="a"))
                except:  # noqa: E722
                    return
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def with_exit_exception_after_return(self, flag):
        """Positive: a context manager's exit can raise after a return in its body."""
        try:
            with flag:
                try:
                    current_domain.repository_for(Account).add(Account(name="a"))
                except:  # noqa: E722
                    return
                return
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def augmented_attribute_exception(self, flag):
        """Positive: an augmented assignment to an attribute can raise."""
        current_domain.repository_for(Customer).add(Customer(name="c"))
        try:
            flag.count += 1
        except TypeError:
            current_domain.repository_for(Account).add(Account(name="a"))

    def augmented_subscript_exception(self, flag):
        """Positive: an augmented assignment to a subscript can raise."""
        current_domain.repository_for(Customer).add(Customer(name="c"))
        try:
            flag["count"] += 1
        except TypeError:
            current_domain.repository_for(Account).add(Account(name="a"))

    def augmented_assignment_in_exclusive_branch(self, flag):
        """Negative: an augmented assignment does not join exclusive branches."""
        count = 0
        if flag:
            current_domain.repository_for(Customer).add(Customer(name="c"))
            count += 1
        else:
            current_domain.repository_for(Account).add(Account(name="a"))

    def exclusive_handler_bodies(self, flag):
        """Negative: a run enters at most one handler."""
        try:
            flag()
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))
        except TypeError:
            current_domain.repository_for(Account).add(Account(name="a"))

    def handler_type_after_match(self, flag):
        """Negative: a type is evaluated only when no earlier handler matched."""
        try:
            flag()
        except TypeError:
            current_domain.repository_for(Account).add(Account(name="a"))
        except (
            current_domain.repository_for(Customer).add(Customer(name="c")),
            ValueError,
        )[1]:
            pass

    def bare_handler_after_type_write(self, flag):
        """Positive: a bare handler runs after an earlier type is evaluated."""
        try:
            flag()
        except (
            current_domain.repository_for(Customer).add(Customer(name="c")),
            ValueError,
        )[1]:
            pass
        except:  # noqa: E722
            current_domain.repository_for(Account).add(Account(name="a"))

    def except_star_type_write(self, flag):
        """Positive: a later except* handler runs after an earlier type is evaluated."""
        try:
            flag()
        except* (
            current_domain.repository_for(Customer).add(Customer(name="c")),
            ValueError,
        )[1]:
            pass
        except* TypeError:
            current_domain.repository_for(Account).add(Account(name="a"))

    def wildcard_case_returns(self, flag):
        """Negative: no subject falls through a match with a wildcard case."""
        current_domain.repository_for(Account).add(Account(name="a"))
        match flag:
            case 1:
                raise SomeError
            case _:
                raise SomeError
        current_domain.repository_for(Customer).add(Customer(name="c"))

    def capture_case_returns(self, flag):
        """Negative: a capture pattern matches every subject."""
        current_domain.repository_for(Account).add(Account(name="a"))
        match flag:
            case (1 | _) as captured:
                raise SomeError(captured)
        current_domain.repository_for(Customer).add(Customer(name="c"))

    def guarded_wildcard_falls_through(self, flag):
        """Positive: a wildcard case with a guard can be skipped."""
        current_domain.repository_for(Account).add(Account(name="a"))
        match flag:
            case _ if flag:
                raise SomeError
        current_domain.repository_for(Customer).add(Customer(name="c"))

    def endless_loop_raises(self, flag):
        """Negative: a ``while True`` loop without a break never finishes."""
        current_domain.repository_for(Account).add(Account(name="a"))
        while True:
            if flag():
                raise SomeError
        current_domain.repository_for(Customer).add(Customer(name="c"))

    def endless_loop_skips_else(self, flag):
        """Negative: a ``while True`` loop never runs its ``else`` block."""
        current_domain.repository_for(Account).add(Account(name="a"))
        while True:
            if flag():
                break
        else:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def endless_loop_breaks(self, flag):
        """Positive: a break leaves a ``while True`` loop."""
        current_domain.repository_for(Account).add(Account(name="a"))
        while True:
            if flag():
                break
        current_domain.repository_for(Customer).add(Customer(name="c"))

    def wildcard_pattern_cannot_raise(self, flag):
        """Negative: a wildcard case compares nothing."""
        current_domain.repository_for(Account).add(Account(name="a"))
        try:
            match 1:
                case _:
                    return
        except:  # noqa: E722
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def plain_function_cannot_raise(self, flag):
        """Negative: a function without defaults or decorators only binds a name."""
        current_domain.repository_for(Account).add(Account(name="a"))
        try:

            def nested(value):
                return value

        except:  # noqa: E722
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def function_default_exception(self, flag):
        """Positive: a function's default is evaluated at its definition."""
        current_domain.repository_for(Account).add(Account(name="a"))
        try:

            def nested(value=flag.default):
                return value

        except:  # noqa: E722
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def literal_default_cannot_raise(self, flag):
        """Negative: a literal default and an annotation raise nothing."""
        try:

            def nested(value: int = 1, *, other: str = "x") -> None:
                return None

        except:  # noqa: E722
            current_domain.repository_for(Customer).add(Customer(name="c"))
        current_domain.repository_for(Account).add(Account(name="a"))

    def function_decorator_exception(self, flag):
        """Positive: applying a decorator can raise."""
        try:

            @flag
            def nested():
                return None

        except:  # noqa: E722
            current_domain.repository_for(Customer).add(Customer(name="c"))
        current_domain.repository_for(Account).add(Account(name="a"))

    def value_or_wildcard_pattern_exception(self, flag):
        """Positive: ``flag.value | _`` reads ``flag.value`` before it matches."""
        try:
            match 1:
                case flag.value | _:
                    return
        except:  # noqa: E722
            current_domain.repository_for(Customer).add(Customer(name="c"))
        current_domain.repository_for(Account).add(Account(name="a"))

    def function_default_write(self, flag):
        """Positive: a nested function's default runs in the method."""

        def nested(value=current_domain.repository_for(Account).add(Account(name="a"))):  # noqa: B008
            return value

        current_domain.repository_for(Customer).add(Customer(name="c"))

    def lambda_default_write(self, flag):
        """Positive: a lambda's default runs in the method."""
        nested = (
            lambda value=current_domain.repository_for(Account).add(  # noqa: B008
                Account(name="a")  # noqa: B008
            ): value
        )
        current_domain.repository_for(Customer).add(Customer(name="c"))
        return nested

    def class_keyword_write(self, flag):
        """Positive: a nested class's keyword argument runs in the method."""

        class Nested(
            flag.base,
            option=current_domain.repository_for(Account).add(Account(name="a")),
        ):
            pass

        current_domain.repository_for(Customer).add(Customer(name="c"))

    def plain_class_cannot_raise(self, flag):
        """Negative: a class with plain contents raises nothing."""
        try:

            class Nested:
                """Plain contents."""

                size: int = 1

                def method(self):
                    return flag.missing

        except:  # noqa: E722
            current_domain.repository_for(Customer).add(Customer(name="c"))
        current_domain.repository_for(Account).add(Account(name="a"))

    def class_base_exception(self, flag):
        """Positive: a base class can raise while the class is created."""
        try:

            class Nested(flag):
                pass

        except:  # noqa: E722
            current_domain.repository_for(Customer).add(Customer(name="c"))
        current_domain.repository_for(Account).add(Account(name="a"))

    def class_decorator_exception(self, flag):
        """Positive: applying a class decorator can raise."""
        try:

            @flag
            class Nested:
                pass

        except:  # noqa: E722
            current_domain.repository_for(Customer).add(Customer(name="c"))
        current_domain.repository_for(Account).add(Account(name="a"))

    def annotation_write(self, flag):
        """Negative: the analysis leaves out a write in an annotation."""

        def nested(
            value: current_domain.repository_for(Account).add(Account(name="a")),
        ):
            return value

        current_domain.repository_for(Customer).add(Customer(name="c"))

    def lambda_body_write(self, flag):
        """Negative: a lambda's body belongs to the lambda."""
        flag.set(lambda: current_domain.repository_for(Account).add(Account(name="a")))
        current_domain.repository_for(Customer).add(Customer(name="c"))

    def suppress_through_module(self, flag):
        """Positive: ``contextlib.suppress`` stops the exception between the writes."""
        with contextlib.suppress(SomeError):
            current_domain.repository_for(Customer).add(Customer(name="c"))
            raise SomeError
        current_domain.repository_for(Account).add(Account(name="a"))

    def suppress_stops_inner_exit(self, flag):
        """Positive: ``suppress`` stops an exception of a later context manager."""
        with suppress(SomeError), flag:
            current_domain.repository_for(Customer).add(Customer(name="c"))
            raise SomeError
        current_domain.repository_for(Account).add(Account(name="a"))

    def suppress_inside_other_manager(self, flag):
        """Negative: ``suppress`` does not stop an earlier manager's exceptions."""
        current_domain.repository_for(Customer).add(Customer(name="c"))
        with flag, suppress(SomeError):
            return
        current_domain.repository_for(Account).add(Account(name="a"))

    def other_manager_lets_exception_out(self, flag):
        """Negative: a context manager other than ``suppress`` stops nothing."""
        with flag.suppress(SomeError):
            current_domain.repository_for(Customer).add(Customer(name="c"))
            raise SomeError
        current_domain.repository_for(Account).add(Account(name="a"))

    def shadowed_suppress(self, flag):
        """Negative: a local name hides the imported ``suppress``."""
        suppress = flag.suppress
        with suppress(SomeError):
            current_domain.repository_for(Customer).add(Customer(name="c"))
            raise SomeError
        current_domain.repository_for(Account).add(Account(name="a"))

    def suppress_of_nothing(self, flag):
        """Negative: ``suppress()`` with no exception type stops nothing."""
        with suppress():  # noqa: B022
            current_domain.repository_for(Customer).add(Customer(name="c"))
            raise SomeError
        current_domain.repository_for(Account).add(Account(name="a"))

    def suppress_imported_in_method(self, flag):
        """Positive: an import in the method binds ``contextlib.suppress``."""
        from contextlib import suppress as ignore

        with ignore(SomeError):
            current_domain.repository_for(Customer).add(Customer(name="c"))
            raise SomeError
        current_domain.repository_for(Account).add(Account(name="a"))

    def except_star_leaves_rest_of_group(self, flag):
        """Positive: the rest of a group leaves after an ``except*`` handler finishes."""
        try:
            try:
                flag()
            except* ValueError:
                try:
                    current_domain.repository_for(Account).add(Account(name="a"))
                except:  # noqa: E722
                    flag = None
        except* TypeError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def endless_loop_test_cannot_raise(self, flag):
        """Negative: ``True`` as a loop test raises nothing."""
        try:
            while True:
                try:
                    current_domain.repository_for(Account).add(Account(name="a"))
                    break
                except:  # noqa: E722, S112
                    continue
        except ValueError:
            current_domain.repository_for(Customer).add(Customer(name="c"))

    def for_target_write(self, flag):
        """Positive: a for target runs before its loop body."""
        holder = {}
        for holder[
            current_domain.repository_for(Account).add(Account(name="a"))
        ] in flag:
            pass
        current_domain.repository_for(Customer).add(Customer(name="c"))

    def with_target_write(self, flag):
        """Positive: a with target runs after its context expression."""
        with (
            flag as flag[current_domain.repository_for(Account).add(Account(name="a"))]
        ):
            pass
        current_domain.repository_for(Customer).add(Customer(name="c"))

    def return_write(self, flag):
        """Positive: a return expression runs before the normal return exit."""
        current_domain.repository_for(Customer).add(Customer(name="c"))
        return current_domain.repository_for(Account).add(Account(name="a"))


# Subscribers.


class ProcessesDeposit(Subscriber, stream="bank", idempotent=True):
    """Processes Deposit with no ``asynchronous`` argument."""

    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]))


class ProcessesDepositWithoutIdempotency(Subscriber, stream="bank", idempotent=False):
    def __call__(self, payload):
        current_domain.process(Deposit(account_id=payload["id"]))


class ProcessesNamedDeposit(Subscriber, stream="bank", idempotent=True):
    """Processes Deposit through a local name bound to its construction."""

    def __call__(self, payload):
        cmd = Deposit(account_id=payload["id"])
        current_domain.process(cmd)


class ProcessesDepositInComprehensionIterable(
    Subscriber, stream="bank", idempotent=True
):
    """Processes a named Deposit in the outermost iterable of a comprehension."""

    def __call__(self, payload):
        cmd = Deposit(account_id=payload["id"])
        return [str(result) for result in [current_domain.process(cmd)]]


class ProcessesDepositNamedByWalrus(Subscriber, stream="bank", idempotent=True):
    """Names the command with a walrus in the expression that processes it."""

    def __call__(self, payload):
        return (cmd := Deposit(account_id=payload["id"])) and current_domain.process(
            cmd
        )


class ProcessesReboundCommand(Subscriber, stream="bank", idempotent=True):
    """A walrus rebinds ``cmd`` in the expression that processes it."""

    def __call__(self, payload):
        cmd = Deposit(account_id=payload["id"])
        return (cmd := payload["command"]) and current_domain.process(cmd)


class ProcessesGlobalBeforeWalrus(Subscriber, stream="bank", idempotent=True):
    """Processes the module's command, then may rebind it with a walrus."""

    def __call__(self, payload):
        global shared_command
        return current_domain.process(shared_command) or (
            shared_command := Deposit(account_id=payload["id"])
        )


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
