from unittest import mock

import pytest

from protean import Aggregate, DomainService
from protean.core import domain_service
from protean.exceptions import IncorrectUsageError, NotSupportedError
from protean.utils import _fully_qualified_name


class Aggregate1(Aggregate):
    pass


class Aggregate2(Aggregate):
    pass


class perform_something(DomainService):
    def __call__(self):
        print("Performing complex process...")


def test_that_base_domain_service_class_cannot_be_instantiated():
    with pytest.raises(NotSupportedError):
        DomainService()


def test_that_domain_service_can_be_instantiated(test_domain):
    test_domain.register(Aggregate1)
    test_domain.register(Aggregate2)
    test_domain.register(perform_something, part_of=[Aggregate1, Aggregate2])
    service = perform_something(Aggregate1(), Aggregate2())
    assert service is not None


def test_that_domain_service_needs_to_be_associated_with_at_least_2_aggregates(
    test_domain,
):
    with pytest.raises(IncorrectUsageError):

        class bad_domain_service(DomainService, part_of=[Aggregate1]):
            pass

        test_domain.register(bad_domain_service)


def test_that_domain_service_is_a_callable_class(test_domain):
    test_domain.register(Aggregate1)
    test_domain.register(Aggregate2)
    test_domain.register(perform_something, part_of=[Aggregate1, Aggregate2])
    assert callable(perform_something(Aggregate1(), Aggregate2()))


def test_that_domain_service_can_be_registered_with_domain(test_domain):
    test_domain.register(perform_something, part_of=[Aggregate1, Aggregate2])

    assert (
        _fully_qualified_name(perform_something) in test_domain.registry.domain_services
    )


def test_that_domain_service_can_be_registered_via_annotations(test_domain):
    class AnnotatedDomainService(DomainService, part_of=[Aggregate1, Aggregate2]):
        def special_method(self):
            pass

    test_domain.register(AnnotatedDomainService)

    assert (
        _fully_qualified_name(AnnotatedDomainService)
        in test_domain.registry.domain_services
    )


def test_that_domain_service_is_associated_with_aggregates(test_domain):
    class Aggregate3(Aggregate):
        pass

    test_domain.register(Aggregate3)

    class Aggregate4(Aggregate):
        pass

    test_domain.register(Aggregate4)

    class do_something(DomainService, part_of=[Aggregate3, Aggregate4]):
        pass

    test_domain.register(do_something)

    assert _fully_qualified_name(do_something) in test_domain.registry.domain_services
    assert (
        Aggregate3
        in test_domain.registry.domain_services[
            _fully_qualified_name(do_something)
        ].cls.meta_.part_of
    )
    assert (
        Aggregate4
        in test_domain.registry.domain_services[
            _fully_qualified_name(do_something)
        ].cls.meta_.part_of
    )


def test_call_to_wrap_methods_with_invariant_calls(test_domain):
    # The mock returns a domain service, so registration can continue.
    with mock.patch.object(
        domain_service,
        "wrap_methods_with_invariant_calls",
        return_value=perform_something,
    ) as mock_wrap:
        test_domain.register(perform_something, part_of=[Aggregate1, Aggregate2])

        mock_wrap.assert_called_once()
