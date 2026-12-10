"""A domain's ``identity_function`` must have a caller, or ``Domain.init()`` raises."""

import itertools

import pytest

from protean.core.aggregate import BaseAggregate
from protean.core.entity import BaseEntity
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import Auto, String


def _counter_function():
    ids = itertools.count(1000)
    return lambda: next(ids)


def _own_function():
    return "own-id"


@pytest.mark.no_test_domain
class TestUnusedIdentityFunctionRaises:
    def test_function_with_default_uuid_strategy_raises(self):
        domain = Domain(name="Shop", identity_function=_counter_function())

        @domain.aggregate
        class Thing:
            name = String()

        with pytest.raises(ConfigurationError) as exc:
            domain.init(traverse=False)

        message = exc.value.args[0]["element"]
        assert "`identity_function`" in message
        assert "`identity_strategy`" in message
        assert '`identity_strategy = "function"`' in message

    def test_auto_field_with_its_own_function_does_not_use_the_domain_function(
        self,
    ):
        domain = Domain(name="Shop", identity_function=_counter_function())

        @domain.aggregate
        class Ticket:
            ticket_id = Auto(
                identifier=True,
                identity_strategy="function",
                identity_function=_own_function,
            )

        with pytest.raises(ConfigurationError, match="`identity_function`"):
            domain.init(traverse=False)

    def test_auto_field_with_uuid_strategy_does_not_use_the_domain_function(self):
        domain = Domain(name="Shop", identity_function=_counter_function())

        @domain.aggregate
        class Ticket:
            ticket_id = Auto(identifier=True, identity_strategy="uuid")

        with pytest.raises(ConfigurationError, match="`identity_function`"):
            domain.init(traverse=False)

    def test_auto_field_on_an_abstract_element_does_not_use_the_domain_function(
        self,
    ):
        domain = Domain(name="Shop", identity_function=_counter_function())

        @domain.aggregate(abstract=True)
        class BaseTicket:
            ticket_id = Auto(identifier=True, identity_strategy="function")

        @domain.aggregate
        class Thing:
            name = String()

        with pytest.raises(ConfigurationError, match="`identity_function`"):
            domain.init(traverse=False)

    def test_increment_auto_field_does_not_use_the_domain_function(self):
        domain = Domain(name="Shop", identity_function=_counter_function())

        @domain.aggregate
        class Ticket:
            ticket_id = Auto(
                identifier=True, identity_strategy="function", increment=True
            )

        with pytest.raises(ConfigurationError, match="`identity_function`"):
            domain.init(traverse=False)

    def test_auto_field_with_a_default_does_not_use_the_domain_function(self):
        domain = Domain(name="Shop", identity_function=_counter_function())

        @domain.aggregate
        class Ticket:
            ticket_id = Auto(
                identifier=True, identity_strategy="function", default="fixed"
            )

        with pytest.raises(ConfigurationError, match="`identity_function`"):
            domain.init(traverse=False)

    def test_validate_all_reports_the_unused_function(self):
        domain = Domain(name="Shop", identity_function=_counter_function())

        class Thing(BaseAggregate):
            name = String()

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


@pytest.mark.no_test_domain
class TestUsedIdentityFunctionPasses:
    def test_function_strategy_uses_the_domain_function(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        domain.config["identity_strategy"] = "function"

        @domain.aggregate
        class Thing:
            name = String()

        domain.init(traverse=False)
        with domain.domain_context():
            assert Thing(name="x").id == 1000

    def test_identifier_auto_field_relying_on_the_domain_function_passes(self):
        domain = Domain(name="Shop", identity_function=_counter_function())

        @domain.aggregate
        class Ticket:
            ticket_id = Auto(identifier=True, identity_strategy="function")

        domain.init(traverse=False)
        with domain.domain_context():
            # `Auto` holds a string, so the integer arrives as "1000".
            assert Ticket().ticket_id == "1000"

    def test_non_identifier_auto_field_counts(self):
        domain = Domain(name="Shop", identity_function=_counter_function())

        @domain.aggregate
        class Ticket:
            reference = Auto(identity_strategy="function")

        domain.init(traverse=False)

    def test_concrete_subclass_of_an_abstract_element_counts(self):
        domain = Domain(name="Shop", identity_function=_counter_function())

        @domain.aggregate(abstract=True)
        class BaseTicket:
            ticket_id = Auto(identifier=True, identity_strategy="function")

        @domain.aggregate
        class Ticket(BaseTicket):
            name = String()

        domain.init(traverse=False)
        with domain.domain_context():
            assert Ticket(name="x").ticket_id == "1000"

    def test_auto_field_on_an_entity_counts(self):
        domain = Domain(name="Shop", identity_function=_counter_function())

        @domain.aggregate
        class Order:
            name = String()

        @domain.entity(part_of=Order)
        class LineItem:
            line_id = Auto(identifier=True, identity_strategy="function")

        domain.init(traverse=False)

    def test_inherited_auto_field_counts(self):
        domain = Domain(name="Shop", identity_function=_counter_function())

        class Base(BaseEntity):
            line_id = Auto(identifier=True, identity_strategy="function")

        @domain.aggregate
        class Order:
            name = String()

        class LineItem(Base):
            label = String()

        domain.register(LineItem, part_of=Order)
        domain.init(traverse=False)

    def test_no_identity_function_with_uuid_strategy_passes(self):
        domain = Domain(name="Shop")

        @domain.aggregate
        class Thing:
            name = String()

        domain.init(traverse=False)
