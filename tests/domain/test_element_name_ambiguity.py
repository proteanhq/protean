import pytest

from protean import Aggregate, Event
from protean.exceptions import ConfigurationError
from protean.utils import DomainObjects, fqn


class StatusA(Aggregate):
    label: str | None = None


class StatusB(Aggregate):
    label: str | None = None


class Notification(Aggregate):
    message: str | None = None


class NotificationEvent(Event, part_of=Notification):
    message: str | None = None


# Lookup by a shared class name raises, because returning the first match would
# give a result that changes from run to run.
class TestAmbiguousElementNameLookup:
    def test_single_element_resolves_normally(self, test_domain):
        test_domain.register(StatusA)
        test_domain.init(traverse=False)

        record = test_domain._get_element_by_name((DomainObjects.AGGREGATE,), "StatusA")
        assert record.cls is StatusA

    def test_ambiguous_name_raises_configuration_error(self, test_domain):
        StatusB.__name__ = "StatusA"
        StatusB.__module__ = "payments.models"

        test_domain.register(StatusA)
        test_domain.register(StatusB)
        test_domain.init(traverse=False)

        with pytest.raises(ConfigurationError) as exc:
            test_domain._get_element_by_name((DomainObjects.AGGREGATE,), "StatusA")

        error_msg = exc.value.args[0]["element"]
        assert "Multiple elements" in error_msg
        assert "StatusA" in error_msg
        assert "fully qualified name" in error_msg

        # Other tests use StatusB, so the test restores its name.
        StatusB.__name__ = "StatusB"
        StatusB.__module__ = __name__

    def test_same_name_different_type_resolves_correctly(self, test_domain):
        NotificationEvent.__name__ = "Notification"
        try:
            test_domain.register(Notification)
            test_domain.register(NotificationEvent)
            test_domain.init(traverse=False)

            record = test_domain._get_element_by_name(
                (DomainObjects.AGGREGATE,), "Notification"
            )
            assert record.cls is Notification
        finally:
            NotificationEvent.__name__ = "NotificationEvent"

    def test_nonexistent_name_raises_configuration_error(self, test_domain):
        test_domain.register(StatusA)
        test_domain.init(traverse=False)

        with pytest.raises(ConfigurationError) as exc:
            test_domain._get_element_by_name((DomainObjects.AGGREGATE,), "NonExistent")

        assert "not registered" in exc.value.args[0]["element"]

    def test_fqn_lookup_bypasses_ambiguity(self, test_domain):
        StatusB.__name__ = "StatusA"
        StatusB.__module__ = "payments.models"

        test_domain.register(StatusA)
        test_domain.register(StatusB)
        test_domain.init(traverse=False)

        record = test_domain._get_element_by_fully_qualified_name(
            (DomainObjects.AGGREGATE,), fqn(StatusA)
        )
        assert record.cls is StatusA

        # Other tests use StatusB, so the test restores its name.
        StatusB.__name__ = "StatusB"
        StatusB.__module__ = __name__

    def test_ambiguous_error_lists_all_qualified_names(self, test_domain):
        StatusB.__name__ = "StatusA"
        StatusB.__module__ = "payments.models"

        test_domain.register(StatusA)
        test_domain.register(StatusB)
        test_domain.init(traverse=False)

        with pytest.raises(ConfigurationError) as exc:
            test_domain._get_element_by_name((DomainObjects.AGGREGATE,), "StatusA")

        error_msg = exc.value.args[0]["element"]

        assert fqn(StatusA) in error_msg
        assert fqn(StatusB) in error_msg

        # Other tests use StatusB, so the test restores its name.
        StatusB.__name__ = "StatusB"
        StatusB.__module__ = __name__
