import warnings

import pytest

from protean import Aggregate
from protean._deprecation import ProteanDeprecationWarning
from protean.exceptions import ConfigurationError
from protean.fields import Integer, String


class TestEventSourcedCanonicalOption:
    def test_event_sourced_true_sets_internal_flag(self, test_domain):
        class Person(Aggregate, event_sourced=True):
            name: String()
            age: Integer()

        test_domain.register(Person)

        assert Person.meta_.is_event_sourced is True

    def test_event_sourced_false_sets_internal_flag(self, test_domain):
        class Person(Aggregate, event_sourced=False):
            name: String()

        test_domain.register(Person)

        assert Person.meta_.is_event_sourced is False

    def test_event_sourced_via_register(self, test_domain):
        class Person(Aggregate, event_sourced=True):
            name: String()

        test_domain.register(Person)

        assert Person.meta_.is_event_sourced is True

    def test_event_sourced_emits_no_deprecation_warning(self, test_domain):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            class Person(Aggregate, event_sourced=True):
                name: String()

            test_domain.register(Person)

        assert not any(
            issubclass(w.category, ProteanDeprecationWarning) for w in caught
        )

    def test_no_option_emits_no_deprecation_warning(self, test_domain):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            class Person(Aggregate):
                name: String()

            test_domain.register(Person)

        assert not any(
            issubclass(w.category, ProteanDeprecationWarning) for w in caught
        )

    def test_non_bool_value_coerced_to_bool(self, test_domain):
        # `event_sourced=None` must land on `meta_` as the documented `bool`
        # (False), not leak `None` onto the IR wire node.
        class Person(Aggregate, event_sourced=None):
            name: String()

        test_domain.register(Person)

        assert Person.meta_.is_event_sourced is False


RENAMED = r"Renamed option\(s\): `is_event_sourced` is now `event_sourced`"


class TestIsEventSourcedOptionRaises:
    def test_decorator_raises(self, test_domain):
        with pytest.raises(ConfigurationError, match=RENAMED):

            class Person(Aggregate, event_sourced=True):
                name: String()

            test_domain.register(Person)

    def test_register_raises(self, test_domain):
        class Person(Aggregate, event_sourced=True):
            name: String()

        with pytest.raises(ConfigurationError, match=RENAMED):
            test_domain.register(Person)

    def test_direct_aggregate_call_raises(self, test_domain):
        class Person(Aggregate, event_sourced=True):
            name: String()

        with pytest.raises(ConfigurationError, match=RENAMED):
            test_domain.register(Person)

    def test_false_value_raises(self, test_domain):
        class Person(Aggregate, event_sourced=False):
            name: String()

        with pytest.raises(ConfigurationError, match=RENAMED):
            test_domain.register(Person)

    def test_raises_when_given_with_event_sourced(self, test_domain):
        class Person(Aggregate, event_sourced=True):
            name: String()

        with pytest.raises(ConfigurationError, match=RENAMED):
            test_domain.register(Person)
