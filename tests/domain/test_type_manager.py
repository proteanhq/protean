"""Most tests reach ``TypeManager`` through ``Domain.init()``, the path production uses."""

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.command import BaseCommand
from protean.core.event import BaseEvent
from protean.core.upcaster import BaseUpcaster
from protean.exceptions import IncorrectUsageError
from protean.fields import Integer, String


class Account(BaseAggregate):
    name: String(required=True)


class CreateAccount(BaseCommand):
    name: String(required=True)


class AccountCreated(BaseEvent):
    name: String(required=True)


class UpcastAccountCreated(BaseUpcaster):
    def upcast(self, data):
        return data


class TestSetAndRecordTypes:
    def test_event_type_is_set(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated, part_of=Account)
        test_domain.init(traverse=False)

        assert hasattr(AccountCreated, "__type__")
        assert AccountCreated.__type__ == "Test.AccountCreated.v1"

    def test_command_type_is_set(self, test_domain):
        test_domain.register(Account)
        test_domain.register(CreateAccount, part_of=Account)
        test_domain.init(traverse=False)

        assert hasattr(CreateAccount, "__type__")
        assert CreateAccount.__type__ == "Test.CreateAccount.v1"

    def test_type_format_is_domain_class_version(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated, part_of=Account)
        test_domain.register(CreateAccount, part_of=Account)
        test_domain.init(traverse=False)

        for cls in [AccountCreated, CreateAccount]:
            parts = cls.__type__.split(".")
            assert len(parts) == 3
            assert parts[0] == "Test"
            assert parts[1] == cls.__name__
            assert parts[2] == f"v{cls.__version__}"

    def test_typed_events_are_recorded_in_events_and_commands(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated, part_of=Account)
        test_domain.register(CreateAccount, part_of=Account)
        test_domain.init(traverse=False)

        registry = test_domain._events_and_commands
        assert "Test.AccountCreated.v1" in registry
        assert registry["Test.AccountCreated.v1"] is AccountCreated
        assert "Test.CreateAccount.v1" in registry
        assert registry["Test.CreateAccount.v1"] is CreateAccount

    def test_versioned_event_type_string(self, test_domain):
        class V2Event(BaseEvent):
            __version__ = 2
            value: String()

        test_domain.register(Account)
        test_domain.register(V2Event, part_of=Account)
        test_domain.init(traverse=False)

        assert V2Event.__type__ == "Test.V2Event.v2"

    def test_multiple_events_and_commands_all_recorded(self, test_domain):
        class DeactivateAccount(BaseCommand):
            account_id: String(required=True)

        class AccountDeactivated(BaseEvent):
            account_id: String(required=True)

        test_domain.register(Account)
        test_domain.register(AccountCreated, part_of=Account)
        test_domain.register(AccountDeactivated, part_of=Account)
        test_domain.register(CreateAccount, part_of=Account)
        test_domain.register(DeactivateAccount, part_of=Account)
        test_domain.init(traverse=False)

        registry = test_domain._events_and_commands
        assert len(registry) >= 4
        assert "Test.AccountCreated.v1" in registry
        assert "Test.AccountDeactivated.v1" in registry
        assert "Test.CreateAccount.v1" in registry
        assert "Test.DeactivateAccount.v1" in registry


class TestRegisterExternalEvent:
    def test_external_event_is_registered(self, test_domain):
        class ExternalEvent(BaseEvent):
            data: String()

        test_domain.register_external_event(
            ExternalEvent, "OtherDomain.ExternalEvent.v1"
        )

        assert "OtherDomain.ExternalEvent.v1" in test_domain._events_and_commands
        assert (
            test_domain._events_and_commands["OtherDomain.ExternalEvent.v1"]
            is ExternalEvent
        )

    def test_external_event_type_string_is_set_on_class(self, test_domain):
        class ExternalEvent(BaseEvent):
            data: String()

        test_domain.register_external_event(ExternalEvent, "Billing.PaymentReceived.v1")

        assert ExternalEvent.__type__ == "Billing.PaymentReceived.v1"

    def test_external_event_not_in_domain_registry(self, test_domain):
        class ExternalEvent(BaseEvent):
            data: String()

        test_domain.register_external_event(ExternalEvent, "Ext.ExternalEvent.v1")

        assert "Ext.ExternalEvent.v1" in test_domain._events_and_commands

        from protean.utils import _fully_qualified_name

        assert _fully_qualified_name(ExternalEvent) not in test_domain.registry.events

    def test_registering_non_event_class_raises_error(self, test_domain):
        class NotAnEvent:
            pass

        with pytest.raises(IncorrectUsageError, match="is not an Event"):
            test_domain.register_external_event(NotAnEvent, "Foo.NotAnEvent.v1")

    def test_registering_command_as_external_event_raises_error(self, test_domain):
        class SomeCommand(BaseCommand):
            value: String()

        with pytest.raises(IncorrectUsageError, match="is not an Event"):
            test_domain.register_external_event(SomeCommand, "Foo.SomeCommand.v1")


class TestGenerateFactEventClasses:
    def test_fact_event_generated_for_aggregate(self, test_domain):
        class Order(BaseAggregate):
            item: String(required=True)

        test_domain.register(Order, fact_events=True)
        test_domain.init(traverse=False)

        fact_event_name = "OrderFactEvent"
        fact_records = [
            record
            for name, record in test_domain.registry.events.items()
            if fact_event_name in name
        ]
        assert len(fact_records) == 1
        assert issubclass(fact_records[0].cls, BaseEvent)

    def test_fact_event_not_generated_when_disabled(self, test_domain):
        class SimpleAggregate(BaseAggregate):
            value: String()

        test_domain.register(SimpleAggregate)
        test_domain.init(traverse=False)

        fact_records = [
            record
            for name, record in test_domain.registry.events.items()
            if "SimpleAggregateFactEvent" in name
        ]
        assert len(fact_records) == 0

    def test_fact_event_has_aggregate_fields(self, test_domain):
        from protean.core.aggregate import element_to_fact_event

        class Product(BaseAggregate):
            name: String(required=True)
            sku: String(required=True)

        test_domain.register(Product, fact_events=True)
        test_domain.init(traverse=False)

        # The registry stores DomainRecord wrappers, so the test reads the
        # fields from the class that element_to_fact_event returns.
        fact_cls = element_to_fact_event(Product)
        from protean.utils.reflection import declared_fields

        fact_fields = declared_fields(fact_cls)
        assert "name" in fact_fields
        assert "sku" in fact_fields

    def test_fact_event_receives_type_string(self, test_domain):
        class Shipment(BaseAggregate):
            tracking_number: String()

        test_domain.register(Shipment, fact_events=True)
        test_domain.init(traverse=False)

        fact_records = [
            record
            for name, record in test_domain.registry.events.items()
            if "ShipmentFactEvent" in name
        ]
        assert len(fact_records) == 1
        fact_cls = fact_records[0].cls
        assert hasattr(fact_cls, "__type__")
        assert "ShipmentFactEvent" in fact_cls.__type__


class TestPropertyProxies:
    def test_events_and_commands_proxy(self, test_domain):
        test_domain.register(Account)
        test_domain.register(AccountCreated, part_of=Account)
        test_domain.init(traverse=False)

        proxy_result = test_domain._events_and_commands
        internal_result = test_domain._type_manager.events_and_commands

        assert proxy_result is internal_result

    def test_upcasters_proxy(self, test_domain):
        # The test runs neither init() nor check(). Nothing compares the
        # AccountCreated version with the upcaster's to_version.
        test_domain.register(Account, event_sourced=True)
        test_domain.register(AccountCreated, part_of=Account)
        test_domain.upcaster(
            UpcastAccountCreated,
            event_type=AccountCreated,
            from_version=1,
            to_version=2,
        )

        proxy_result = test_domain._upcasters
        internal_result = test_domain._type_manager.upcasters

        assert proxy_result == internal_result
        assert UpcastAccountCreated in proxy_result

    def test_upcaster_chain_proxy(self, test_domain):
        proxy_result = test_domain._upcaster_chain
        internal_result = test_domain._type_manager.upcaster_chain

        assert proxy_result is internal_result


class TestDomainNameInTypeString:
    @pytest.mark.no_test_domain
    def test_custom_domain_name_in_type_string(self):
        from protean.domain import Domain

        domain = Domain(name="my_billing")

        class Invoice(BaseAggregate):
            amount: Integer()

        class InvoiceCreated(BaseEvent):
            amount: Integer()

        domain.register(Invoice)
        domain.register(InvoiceCreated, part_of=Invoice)
        domain.init(traverse=False)

        assert InvoiceCreated.__type__ == "MyBilling.InvoiceCreated.v1"

    @pytest.mark.no_test_domain
    def test_hyphenated_domain_name_is_camel_cased(self):
        from protean.domain import Domain

        domain = Domain(name="order-management")

        class Ticket(BaseAggregate):
            title: String()

        class TicketOpened(BaseEvent):
            title: String()

        domain.register(Ticket)
        domain.register(TicketOpened, part_of=Ticket)
        domain.init(traverse=False)

        assert TicketOpened.__type__.startswith("OrderManagement.")
