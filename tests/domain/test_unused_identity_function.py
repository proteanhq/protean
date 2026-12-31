"""A domain's ``identity_function`` must have a caller, or ``Domain.init()`` raises."""

import itertools

import pytest

from protean import Aggregate
from protean.domain import Domain
from protean.exceptions import ConfigurationError
from protean.fields import auto


def _counter_function():
    ids = itertools.count(1000)
    return lambda: next(ids)


class Thing(Aggregate):
    name: str | None = None


class TicketWithUuidStrategy(Aggregate):
    ticket_id: str = auto(identifier=True)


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

    def test_auto_field_with_uuid_strategy_does_not_use_the_domain_function(self):
        domain = Domain(name="Shop", identity_function=_counter_function())
        try:
            domain.register(TicketWithUuidStrategy)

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

    def test_no_identity_function_with_uuid_strategy_passes(self):
        domain = Domain(name="Shop")
        try:
            domain.register(Thing)

            domain.init(traverse=False)
        finally:
            domain.close()
