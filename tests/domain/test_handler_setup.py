"""The tests reach ``HandlerConfigurator`` through ``Domain.init()``, the path production uses."""

import pytest

from protean import (
    Aggregate,
    Command,
    CommandHandler,
    Event,
    EventHandler,
    ProcessManager,
    Projection,
    Projector,
    Query,
    QueryHandler,
)
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.fields import Identifier, String
from protean.utils.mixins import handle, read


class Account(Aggregate):
    name: String(required=True)


class CreateAccount(Command, part_of=Account):
    name: String(required=True)


class AccountCreated(Event, part_of=Account):
    name: String(required=True)


class AccountClosed(Event, part_of=Account):
    name: String(required=True)


class OtherAggregate(Aggregate):
    value: String()


class RenameOther(Command, part_of=OtherAggregate):
    value: String()


class AccountCommandHandler(CommandHandler, part_of=Account):
    @handle(CreateAccount)
    def create(self, command: CreateAccount) -> None:
        pass


class DuplicateHandler(CommandHandler, part_of=Account):
    @handle(CreateAccount)
    def create_one(self, command: CreateAccount) -> None:
        pass

    @handle(CreateAccount)
    def create_two(self, command: CreateAccount) -> None:
        pass


class BadHandler(CommandHandler, part_of=Account):
    @handle(AccountCreated)
    def handle_event(self, event: AccountCreated) -> None:
        pass


class MismatchedHandler(CommandHandler, part_of=OtherAggregate):
    @handle(CreateAccount)
    def create(self, command: CreateAccount) -> None:
        pass


class AccountCommandHandlerWithOtherCommand(CommandHandler, part_of=Account):
    @handle(CreateAccount)
    def a_create(self, command: CreateAccount) -> None:
        pass

    @handle(RenameOther)
    def b_rename(self, command: RenameOther) -> None:
        pass


class AccountEventHandler(EventHandler, part_of=Account):
    @handle(AccountCreated)
    def on_created(self, event: AccountCreated) -> None:
        pass


class CatchAllHandler(EventHandler, part_of=Account):
    @handle("$any")
    def on_any(self, event) -> None:
        pass


class AuditHandler(EventHandler, part_of=Account):
    @handle("$any")
    def audit(self, event) -> None:
        pass

    @handle("$any")
    def count(self, event) -> None:
        pass


class ThreeAnyHandler(EventHandler, part_of=Account):
    @handle("$any")
    def first(self, event) -> None:
        pass

    @handle("$any")
    def second(self, event) -> None:
        pass

    @handle("$any")
    def third(self, event) -> None:
        pass


class AnyWithSpecificHandler(EventHandler, part_of=Account):
    @handle("$any")
    def on_any(self, event) -> None:
        pass

    @handle(AccountCreated)
    def on_created(self, event: AccountCreated) -> None:
        pass

    @handle(AccountClosed)
    def on_closed(self, event: AccountClosed) -> None:
        pass


class AliasedAnyHandler(EventHandler, part_of=Account):
    @handle("$any")
    def zeta(self, event) -> None:
        pass

    alpha = zeta


class InheritedAnyHandler(EventHandler, part_of=Account):
    @handle("$any")
    def audit(self, event) -> None:
        pass


class SecondAnyInSubclassHandler(InheritedAnyHandler):
    @handle("$any")
    def count(self, event) -> None:
        pass


class OverriddenAnyHandler(InheritedAnyHandler):
    @handle("$any")
    def audit(self, event) -> None:
        pass


class AccountProjection(Projection):
    name: String()
    account_id: Identifier(identifier=True)


class AccountProjector(
    Projector, projector_for=AccountProjection, aggregates=[Account]
):
    @handle(AccountCreated)
    def on_created(self, event: AccountCreated) -> None:
        pass


class BadProjector(Projector, projector_for=AccountProjection, aggregates=[Account]):
    @handle(CreateAccount)
    def on_command(self, command: CreateAccount) -> None:
        pass


class MixedProjector(Projector, projector_for=AccountProjection, aggregates=[Account]):
    @handle(AccountCreated)
    def a_on_created(self, event: AccountCreated) -> None:
        pass

    @handle(CreateAccount)
    def b_on_command(self, command: CreateAccount) -> None:
        pass


class BadPMWithoutStart(ProcessManager):
    @handle(AccountCreated, correlate="name")
    def on_created(self, event: AccountCreated) -> None:
        pass


class BadPMWithoutCorrelate(ProcessManager):
    @handle(AccountCreated, start=True)
    def on_created(self, event: AccountCreated) -> None:
        pass


class ValidPM(ProcessManager):
    @handle(AccountCreated, start=True, correlate="name")
    def on_created(self, event: AccountCreated) -> None:
        pass


class GetAccount(Query, part_of=AccountProjection):
    account_id: Identifier()


class AccountQueryHandler(QueryHandler, part_of=AccountProjection):
    @read(GetAccount)
    def get_account(self, query: GetAccount):
        pass


class DuplicateQueryHandler(QueryHandler, part_of=AccountProjection):
    @read(GetAccount)
    def get_one(self, query: GetAccount):
        pass

    @read(GetAccount)
    def get_two(self, query: GetAccount):
        pass


class FindAccount(Query, part_of=AccountProjection):
    name: String()


class Projection1(Projection):
    name: String()
    p1_id: Identifier(identifier=True)


class Projection2(Projection):
    value: String()
    p2_id: Identifier(identifier=True)


class GetFromP1(Query, part_of=Projection1):
    some_id: Identifier()


class GetFromP2(Query, part_of=Projection2):
    some_id: Identifier()


class BadQueryHandler(QueryHandler, part_of=Projection2):
    @read(GetFromP1)
    def get(self, query: GetFromP1):
        pass


class MixedQueryHandler(QueryHandler, part_of=Projection1):
    @read(GetFromP1)
    def a_get(self, query: GetFromP1):
        pass

    @read(GetFromP2)
    def b_get_other(self, query: GetFromP2):
        pass


class TestCommandHandlerSetup:
    def test_command_handler_is_wired(self, test_domain):
        test_domain.register(Account)
        test_domain.register(CreateAccount)
        test_domain.register(AccountCommandHandler)
        test_domain.init(traverse=False)

        assert len(AccountCommandHandler._handlers) == 1

    def test_duplicate_command_handler_raises_error(self, test_domain):
        test_domain.register(Account)
        test_domain.register(CreateAccount)
        test_domain.register(DuplicateHandler)

        with pytest.raises(NotSupportedError, match="multiple handlers"):
            test_domain.init(traverse=False)

    def test_command_handler_targeting_non_command_raises_error(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated)
        test_domain.register(BadHandler)

        with pytest.raises(IncorrectUsageError, match="not associated with a command"):
            test_domain.init(traverse=False)

    def test_command_handler_aggregate_mismatch_raises_error(self, test_domain):
        test_domain.register(Account)
        test_domain.register(OtherAggregate)
        test_domain.register(CreateAccount)
        test_domain.register(MismatchedHandler)

        with pytest.raises(
            IncorrectUsageError, match="not associated with the same aggregate"
        ):
            test_domain.init(traverse=False)

    def test_retried_init_rejects_the_same_method_again(self, test_domain):
        # ``a_create`` is wired before ``b_rename`` is rejected, so the first
        # init leaves a filled handler map behind.
        test_domain.register(Account)
        test_domain.register(OtherAggregate)
        test_domain.register(CreateAccount)
        test_domain.register(RenameOther)
        test_domain.register(AccountCommandHandlerWithOtherCommand)

        for _ in range(2):
            with pytest.raises(
                IncorrectUsageError, match="not associated with the same aggregate"
            ):
                test_domain.init(traverse=False)


class TestEventHandlerSetup:
    def test_event_handler_is_wired(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated)
        test_domain.register(AccountEventHandler)
        test_domain.init(traverse=False)

        assert len(AccountEventHandler._handlers) == 1

    def test_any_wildcard_handler_is_wired(self, test_domain):
        test_domain.register(Account)
        test_domain.register(CatchAllHandler)
        test_domain.init(traverse=False)

        assert "$any" in CatchAllHandler._handlers

    def test_two_any_methods_raise_error_naming_handler_and_methods(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AuditHandler)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            "Event handler `AuditHandler` has more than one `$any` method: "
            '`audit` and `count`. Keep one `@handle("$any")` method.'
        )

    def test_three_any_methods_raise_error_on_the_second(self, test_domain):
        test_domain.register(Account)
        test_domain.register(ThreeAnyHandler)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`ThreeAnyHandler`" in str(exc.value)
        assert "`first` and `second`" in str(exc.value)

    def test_one_any_method_beside_specific_methods_is_wired(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated)
        test_domain.register(AccountClosed)
        test_domain.register(AnyWithSpecificHandler)
        test_domain.init(traverse=False)

        handlers = AnyWithSpecificHandler._handlers
        assert handlers["$any"] == {AnyWithSpecificHandler.on_any}
        assert handlers[AccountCreated.__type__] == {AnyWithSpecificHandler.on_created}
        assert handlers[AccountClosed.__type__] == {AnyWithSpecificHandler.on_closed}

    def test_aliased_any_method_error_names_both_attributes(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AliasedAnyHandler)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert "`alpha` and `zeta`" in str(exc.value)

    def test_subclass_adding_a_second_any_method_raises_error(self, test_domain):
        test_domain.register(Account)
        test_domain.register(SecondAnyInSubclassHandler, part_of=Account)

        with pytest.raises(IncorrectUsageError) as exc:
            test_domain.init(traverse=False)

        assert str(exc.value) == (
            "Event handler `SecondAnyInSubclassHandler` has more than one `$any` "
            'method: `audit` and `count`. Keep one `@handle("$any")` method.'
        )

    def test_subclass_overriding_the_any_method_is_wired(self, test_domain):
        test_domain.register(Account)
        test_domain.register(OverriddenAnyHandler, part_of=Account)
        test_domain.init(traverse=False)

        assert OverriddenAnyHandler._handlers["$any"] == {OverriddenAnyHandler.audit}

    def test_retried_init_rejects_the_second_any_method_again(self, test_domain):
        # ``audit`` is wired before ``count`` is rejected, so the first init
        # leaves a filled handler map behind.
        test_domain.register(Account)
        test_domain.register(AuditHandler)

        for _ in range(2):
            with pytest.raises(IncorrectUsageError, match="`audit` and `count`"):
                test_domain.init(traverse=False)


class TestProjectorSetup:
    def test_projector_is_wired(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated)
        test_domain.register(AccountProjection)
        test_domain.register(AccountProjector)
        test_domain.init(traverse=False)

        assert len(AccountProjector._handlers) == 1

    def test_projector_targeting_non_event_raises_error(self, test_domain):
        test_domain.register(Account)
        test_domain.register(CreateAccount)
        test_domain.register(AccountProjection)
        test_domain.register(BadProjector)

        with pytest.raises(IncorrectUsageError, match="not associated with an event"):
            test_domain.init(traverse=False)

    def test_retried_init_rejects_the_same_method_again(self, test_domain):
        # ``a_on_created`` is wired before ``b_on_command`` is rejected, so the
        # first init leaves a filled handler map behind.
        test_domain.register(Account)
        test_domain.register(AccountCreated)
        test_domain.register(CreateAccount)
        test_domain.register(AccountProjection)
        test_domain.register(MixedProjector)

        for _ in range(2):
            with pytest.raises(
                IncorrectUsageError, match="not associated with an event"
            ):
                test_domain.init(traverse=False)


class TestProcessManagerSetup:
    def test_process_manager_missing_start_raises_error(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated)
        test_domain.register(BadPMWithoutStart)

        with pytest.raises(IncorrectUsageError, match="start=True"):
            test_domain.init(traverse=False)

    def test_process_manager_missing_correlate_raises_error(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated)
        test_domain.register(BadPMWithoutCorrelate)

        with pytest.raises(IncorrectUsageError, match="correlate"):
            test_domain.init(traverse=False)

    def test_process_manager_generates_transition_event(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated)
        test_domain.register(ValidPM)
        test_domain.init(traverse=False)

        assert ValidPM._transition_event_cls is not None
        assert hasattr(ValidPM._transition_event_cls, "__type__")

    def test_process_manager_infers_stream_categories(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated)
        test_domain.register(ValidPM)
        test_domain.init(traverse=False)

        assert len(ValidPM.meta_.stream_categories) > 0


class TestQueryHandlerSetup:
    def test_query_handler_is_wired(self, test_domain):
        test_domain.register(AccountProjection)
        test_domain.register(GetAccount)
        test_domain.register(AccountQueryHandler)
        test_domain.init(traverse=False)

        assert len(AccountQueryHandler._handlers) == 1

    def test_query_handler_projection_mismatch_raises_error(self, test_domain):
        test_domain.register(Projection1)
        test_domain.register(Projection2)
        test_domain.register(GetFromP1)
        test_domain.register(BadQueryHandler)

        with pytest.raises(
            IncorrectUsageError, match="not associated with the same projection"
        ):
            test_domain.init(traverse=False)

    def test_retried_init_rejects_the_same_method_again(self, test_domain):
        # ``a_get`` is wired before ``b_get_other`` is rejected, so the first
        # init leaves a filled handler map behind.
        test_domain.register(Projection1)
        test_domain.register(Projection2)
        test_domain.register(GetFromP1)
        test_domain.register(GetFromP2)
        test_domain.register(MixedQueryHandler)

        for _ in range(2):
            with pytest.raises(
                IncorrectUsageError, match="not associated with the same projection"
            ):
                test_domain.init(traverse=False)

    def test_duplicate_query_handler_raises_error(self, test_domain):
        test_domain.register(AccountProjection)
        test_domain.register(GetAccount)
        test_domain.register(DuplicateQueryHandler)

        with pytest.raises(NotSupportedError, match="multiple handlers"):
            test_domain.init(traverse=False)


class TestQueryTypeAssignment:
    def test_query_type_is_set(self, test_domain):
        test_domain.register(AccountProjection)
        test_domain.register(FindAccount)
        test_domain.init(traverse=False)

        assert hasattr(FindAccount, "__type__")
        assert "FindAccount" in FindAccount.__type__
