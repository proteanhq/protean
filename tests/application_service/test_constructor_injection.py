from __future__ import annotations

import pytest

from protean import Aggregate, ApplicationService
from protean.core.application_service import use_case
from protean.exceptions import ConfigurationError, NotSupportedError
from protean.fields import String


@pytest.fixture
def domain(test_domain):
    class Order(Aggregate):
        reference = String()

    test_domain.register(Order)

    class PlaceOrder(ApplicationService, part_of=Order):
        def __init__(self, gateway, notifier=None):
            self.gateway = gateway
            self.notifier = notifier

        @use_case
        def run(self):
            return f"placed via {self.gateway}"

    test_domain.register(PlaceOrder)

    test_domain.init(traverse=False)
    test_domain.PlaceOrder = PlaceOrder
    return test_domain


class TestConstructorInjection:
    def test_a_positional_argument_reaches_the_instance(self, domain):
        """A service that defines ``__init__`` accepts constructor arguments (#1293)."""
        assert domain.PlaceOrder("stripe").gateway == "stripe"

    def test_keyword_arguments_reach_the_instance(self, domain):
        service = domain.PlaceOrder(gateway="stripe", notifier="email")
        assert (service.gateway, service.notifier) == ("stripe", "email")

    def test_a_fake_can_be_injected_for_a_unit_test(self, domain):
        class FakeGateway:
            def charge(self, amount):
                return f"charged {amount}"

        service = domain.PlaceOrder(gateway=FakeGateway())
        assert service.gateway.charge(10) == "charged 10"

    def test_the_base_class_still_refuses_instantiation(self):
        from protean import ApplicationService

        with pytest.raises(NotSupportedError):
            ApplicationService()


@pytest.mark.no_test_domain
class TestUseCaseSaysWhatIsMissing:
    """``no_test_domain`` skips the autouse fixture, which would activate a context."""

    def _service(self):
        from protean import Domain

        domain = Domain(name="NoContext")

        class Order(Aggregate):
            reference = String()

        domain.register(Order)

        class PlaceOrder(ApplicationService, part_of=Order):
            def __init__(self, gateway):
                self.gateway = gateway

            @use_case
            def run(self):
                return f"placed via {self.gateway}"

        domain.register(PlaceOrder)

        domain.init(traverse=False)
        return domain, PlaceOrder

    def test_calling_outside_a_domain_context_names_the_use_case(self):
        _domain, service_cls = self._service()

        with pytest.raises(ConfigurationError) as exc:
            service_cls(gateway="stripe").run()

        message = str(exc.value)
        assert "PlaceOrder.run" in message
        assert "domain_context" in message

    def test_inside_a_context_it_just_runs(self):
        domain, service_cls = self._service()

        with domain.domain_context():
            assert service_cls(gateway="stripe").run() == "placed via stripe"

    def test_the_check_does_not_emit_the_no_domain_warning(self):
        """The guard reads the context stack and never touches ``current_domain``.

        ``current_domain`` is a proxy. Touching it with no context formats a full
        stack trace and warns.
        """
        import warnings

        _domain, service_cls = self._service()

        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            with pytest.raises(ConfigurationError):
                service_cls(gateway="stripe").run()

        assert not caught, (
            "checking for a context should not warn; "
            f"got {[str(w.message)[:60] for w in caught]}"
        )
