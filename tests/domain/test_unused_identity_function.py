"""A domain's ``identity_function`` must have a caller, or ``Domain.init()`` raises."""

import itertools

import pytest

from protean import Aggregate, Entity
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import Auto


def _counter_function():
    ids = itertools.count(1000)
    return lambda: next(ids)


def _own_function():
    return "own-id"


class Thing(Aggregate):
    name: str | None = None


class TicketWithOwnFunction(Aggregate):
    ticket_id = Auto(
        identifier=True,
        identity_strategy="function",
        identity_function=_own_function,
    )


class TicketWithUuidStrategy(Aggregate):
    ticket_id = Auto(identifier=True, identity_strategy="uuid")


class BaseTicket(Aggregate, abstract=True):
    ticket_id = Auto(identifier=True, identity_strategy="function")


class TicketWithDefault(Aggregate):
    ticket_id = Auto(identifier=True, identity_strategy="function", default="fixed")


class TicketWithDefaultFactory(Aggregate):
    ticket_id = Auto(
        identifier=True, identity_strategy="function", default_factory=_own_function
    )


class Ticket(Aggregate):
    ticket_id = Auto(identifier=True, identity_strategy="function")


class TicketWithReference(Aggregate):
    reference = Auto(identity_strategy="function")


class ConcreteTicket(BaseTicket, Aggregate):
    name: str | None = None


class Order(Aggregate):
    name: str | None = None


class LineItem(Entity, part_of=Order):
    line_id = Auto(identifier=True, identity_strategy="function")


class LineItemBase(Entity):
    line_id = Auto(identifier=True, identity_strategy="function")


class InheritedLineItem(LineItemBase, part_of=Order):
    label: str | None = None


@pytest.mark.no_test_domain
class TestUnusedIdentityFunctionRaises:
    def test_function_with_default_uuid_strategy_raises(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(Thing)

            with pytest.raises(ConfigurationError) as exc:
                domain.init(traverse=False)

            message = exc.value.args[0]["element"]
            assert "`identity_function`" in message
            assert "`identity_strategy`" in message
            assert '`identity_strategy = "function"`' in message
        finally:
            domain.close()

    def test_auto_field_with_its_own_function_does_not_use_the_domain_function(
        self,
    ):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(TicketWithOwnFunction)

            with pytest.raises(ConfigurationError, match="`identity_function`"):
                domain.init(traverse=False)
        finally:
            domain.close()

    def test_auto_field_with_uuid_strategy_does_not_use_the_domain_function(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(TicketWithUuidStrategy)

            with pytest.raises(ConfigurationError, match="`identity_function`"):
                domain.init(traverse=False)
        finally:
            domain.close()

    def test_auto_field_on_an_abstract_element_does_not_use_the_domain_function(
        self,
    ):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(Thing)

            with pytest.raises(ConfigurationError, match="`identity_function`"):
                domain.init(traverse=False)
        finally:
            domain.close()

    def test_auto_field_with_a_default_does_not_use_the_domain_function(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(TicketWithDefault)

            with pytest.raises(ConfigurationError, match="`identity_function`"):
                domain.init(traverse=False)
        finally:
            domain.close()

    def test_auto_field_with_a_default_factory_does_not_use_the_domain_function(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(TicketWithDefaultFactory)

            with pytest.raises(ConfigurationError, match="`identity_function`"):
                domain.init(traverse=False)
        finally:
            domain.close()

    def test_validate_all_reports_the_unused_function(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(Thing)
            domain._validator.validate_all()

            errors = [
                error
                for error in domain._validator.errors
                if error["element"] == "_validate_identity_config"
            ]
            assert len(errors) == 1
            assert errors[0]["code"] == "ConfigurationError"
            assert "`identity_function`" in errors[0]["message"]
        finally:
            domain.close()


@pytest.mark.no_test_domain
class TestUsedIdentityFunctionPasses:
    def test_function_strategy_uses_the_domain_function(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.config["identity_strategy"] = "function"
            domain.config["identity_type"] = "integer"

            domain.register(Thing)

            domain.init(traverse=False)
            with domain.domain_context():
                assert Thing(name="x").id == 1000
        finally:
            domain.close()

    def test_identifier_auto_field_relying_on_the_domain_function_passes(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(Ticket)

            domain.init(traverse=False)
            with domain.domain_context():
                # `Auto` holds a string, so the integer arrives as "1000".
                assert Ticket().ticket_id == "1000"
        finally:
            domain.close()

    def test_non_identifier_auto_field_counts(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(TicketWithReference)

            domain.init(traverse=False)
        finally:
            domain.close()

    def test_concrete_subclass_of_an_abstract_element_counts(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(ConcreteTicket)

            domain.init(traverse=False)
            with domain.domain_context():
                assert ConcreteTicket(name="x").ticket_id == "1000"
        finally:
            domain.close()

    def test_auto_field_on_an_entity_counts(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(Order)
            domain.register(LineItem)

            domain.init(traverse=False)
        finally:
            domain.close()

    def test_inherited_auto_field_counts(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(Order)
            domain.register(InheritedLineItem)
            domain.init(traverse=False)
        finally:
            domain.close()

    def test_no_identity_function_with_uuid_strategy_passes(self):
        domain = Domain(name="Shop")
        try:
            domain.register(Thing)

            domain.init(traverse=False)
        finally:
            domain.close()
