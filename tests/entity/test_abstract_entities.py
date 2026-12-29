import pytest

from protean import Aggregate
from protean.exceptions import NotSupportedError
from protean.fields import field


class AbstractRole(Aggregate, abstract=True):
    foo: str | None = field(max_length=25, default=None)


def test_that_abstract_entities_cannot_be_initialized(test_domain):
    with pytest.raises(NotSupportedError) as exc2:
        AbstractRole(foo="Titan")
    assert exc2.value.args[0] == (
        "AbstractRole class has been marked abstract and cannot be instantiated"
    )
