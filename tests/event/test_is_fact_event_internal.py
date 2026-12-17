"""Only fact-event generation sets ``is_fact_event``.

The option stays on ``meta_`` with a default of ``False``.
"""

import pytest

from protean import Aggregate, Command, Event
from protean.exceptions import ConfigurationError
from protean.fields import Identifier, String


class User(Aggregate, fact_events=True):
    name: String()


class TestIsFactEventRejected:
    def test_register_event_with_is_fact_event_raises(self, test_domain):
        class SomeEvent(Event, part_of=User, is_fact_event=True):
            id: Identifier(identifier=True)
            name: String()

        with pytest.raises(ConfigurationError) as exc:
            test_domain.register(SomeEvent)

        assert "is_fact_event" in str(exc.value)
        assert "framework" in str(exc.value)

    def test_event_decorator_with_is_fact_event_raises(self, test_domain):
        with pytest.raises(ConfigurationError) as exc:

            class SomeEvent(Event, part_of=User, is_fact_event=True):
                id: Identifier(identifier=True)
                name: String()

            test_domain.register(SomeEvent)

        assert "is_fact_event" in str(exc.value)
        # The unknown-option message also names "is_fact_event", so "framework"
        # marks the internal-option branch.
        assert "framework" in str(exc.value)

    def test_register_command_with_is_fact_event_raises(self, test_domain):
        class SomeCommand(Command, part_of=User, is_fact_event=True):
            id: Identifier(identifier=True)
            name: String()

        with pytest.raises(ConfigurationError) as exc:
            test_domain.register(SomeCommand)

        assert "is_fact_event" in str(exc.value)
        assert "framework" in str(exc.value)


class TestIsFactEventDefaultPreserved:
    def test_normal_event_has_is_fact_event_false(self, test_domain):
        class SomeEvent(Event, part_of=User):
            id: Identifier(identifier=True)
            name: String()

        test_domain.register(SomeEvent)
        test_domain.init(traverse=False)

        assert SomeEvent.meta_.is_fact_event is False

    def test_generated_fact_event_has_is_fact_event_true(self, test_domain):
        test_domain.register(User)
        test_domain.init(traverse=False)

        event_records = test_domain.registry._elements["EVENT"]
        fact_events = [
            r.cls for r in event_records.values() if r.cls.meta_.is_fact_event
        ]
        assert len(fact_events) >= 1
        for fact_event in fact_events:
            assert fact_event.meta_.is_fact_event is True
