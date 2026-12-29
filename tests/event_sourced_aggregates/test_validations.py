import pytest

from protean import Aggregate
from protean.exceptions import NotSupportedError
from protean.fields import field


def test_exception_on_multiple_identifiers(test_domain):
    with pytest.raises(NotSupportedError) as exc:

        class Person(Aggregate, event_sourced=True):
            email: str = field(identifier=True, max_length=255)
            username: str = field(identifier=True, max_length=255)

    assert "Only one identifier field is allowed" in exc.value.args[0]["_entity"][0]
