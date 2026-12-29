import warnings

import pytest

from protean import Aggregate
from protean._deprecation import ProteanDeprecationWarning
from protean.exceptions import ConfigurationError


class Person(Aggregate):
    name: str | None = None


class EventSourcedPerson(Aggregate, event_sourced=True):
    name: str | None = None
    age: int | None = None


class PersonWithEventSourcedFalse(Aggregate, event_sourced=False):
    name: str | None = None


class PersonWithEventSourcedNone(Aggregate, event_sourced=None):
    name: str | None = None


class TestEventSourcedCanonicalOption:
    def test_event_sourced_true_sets_internal_flag(self, test_domain):
        test_domain.register(EventSourcedPerson)

        assert EventSourcedPerson.meta_.is_event_sourced is True

    def test_event_sourced_false_sets_internal_flag(self, test_domain):
        test_domain.register(PersonWithEventSourcedFalse)

        assert PersonWithEventSourcedFalse.meta_.is_event_sourced is False

    def test_event_sourced_class_keyword_survives_registration(self, test_domain):
        """``register()`` keeps the ``event_sourced`` class keyword."""
        test_domain.register(EventSourcedPerson)

        assert EventSourcedPerson.meta_.is_event_sourced is True

    def test_event_sourced_emits_no_deprecation_warning(self, test_domain):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            class Person(Aggregate, event_sourced=True):
                name: str | None = None

            test_domain.register(Person)

        assert not any(
            issubclass(w.category, ProteanDeprecationWarning) for w in caught
        )

    def test_no_option_emits_no_deprecation_warning(self, test_domain):
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")

            class Person(Aggregate):
                name: str | None = None

            test_domain.register(Person)

        assert not any(
            issubclass(w.category, ProteanDeprecationWarning) for w in caught
        )

    def test_non_bool_value_coerced_to_bool(self, test_domain):
        # `event_sourced=None` must land on `meta_` as the documented `bool`
        # (False), not leak `None` onto the IR wire node.
        test_domain.register(PersonWithEventSourcedNone)

        assert PersonWithEventSourcedNone.meta_.is_event_sourced is False


RENAMED = r"Renamed option\(s\): `is_event_sourced` is now `event_sourced`"
UNKNOWN_KEYWORD = (
    r"Unknown class keyword\(s\) on `Person`: `is_event_sourced` "
    r"\(did you mean 'event_sourced'\?\)"
)


class TestIsEventSourcedOptionRaises:
    def test_class_keyword_raises(self):
        """The ``is_event_sourced`` class keyword raises at class creation."""
        with pytest.raises(ConfigurationError, match=UNKNOWN_KEYWORD):

            class Person(Aggregate, is_event_sourced=True):
                name: str | None = None

    def test_register_raises(self, test_domain):
        with pytest.raises(ConfigurationError, match=RENAMED):
            test_domain.register(Person, is_event_sourced=True)

    def test_direct_aggregate_call_raises(self, test_domain):
        with pytest.raises(ConfigurationError, match=RENAMED):
            test_domain.aggregate(Person, is_event_sourced=True)

    def test_false_value_raises(self):
        """The ``is_event_sourced`` class keyword raises when its value is false."""
        with pytest.raises(ConfigurationError, match=UNKNOWN_KEYWORD):

            class Person(Aggregate, is_event_sourced=False):
                name: str | None = None

    def test_raises_when_given_with_event_sourced(self):
        """The ``is_event_sourced`` class keyword raises beside ``event_sourced``."""
        with pytest.raises(ConfigurationError, match=UNKNOWN_KEYWORD):

            class Person(Aggregate, event_sourced=True, is_event_sourced=True):
                name: str | None = None
