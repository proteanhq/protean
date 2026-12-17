import pytest

from protean import Aggregate, ApplicationService
from protean.exceptions import NotSupportedError
from protean.utils import _fully_qualified_name


class DummyAggregate(Aggregate):
    pass


class DummyApplicationService(ApplicationService, part_of=DummyAggregate):
    def do_application_process(self):
        print("Performing application process...")


class DummyApplicationServiceWithStringPartOf(
    ApplicationService, part_of="DummyAggregate"
):
    def do_application_process(self):
        print("Performing application process...")


class AnnotatedApplicationService(ApplicationService, part_of=DummyAggregate):
    def special_method(self):
        pass


class TestApplicationServiceInitialization:
    def test_that_base_application_service_class_cannot_be_instantiated(self):
        with pytest.raises(NotSupportedError):
            ApplicationService()

    def test_that_application_service_can_be_instantiated(self, test_domain):
        test_domain.register(DummyAggregate)
        test_domain.register(DummyApplicationService)
        service = DummyApplicationService()
        assert service is not None


class TestApplicationServiceRegistration:
    def test_that_application_service_can_be_registered_with_domain(self, test_domain):
        test_domain.register(DummyApplicationService)

        assert (
            _fully_qualified_name(DummyApplicationService)
            in test_domain.registry.application_services
        )

    def test_that_application_service_can_be_registered_via_annotations(
        self, test_domain
    ):
        test_domain.register(AnnotatedApplicationService)

        assert (
            _fully_qualified_name(AnnotatedApplicationService)
            in test_domain.registry.application_services
        )

    def test_that_application_service_part_of_is_resolve_on_domain_init(
        self, test_domain
    ):
        test_domain.register(DummyAggregate)
        test_domain.register(DummyApplicationServiceWithStringPartOf)
        test_domain.init(traverse=False)

        assert DummyApplicationServiceWithStringPartOf.meta_.part_of == DummyAggregate
