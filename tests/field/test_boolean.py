import pytest

from protean import ValueObject
from protean.fields import Boolean


class BoolVO(ValueObject):
    flag: Boolean(required=True)


@pytest.mark.parametrize(
    "value,expected",
    [
        (True, True),
        (False, False),
        (1, True),
        (0, False),
    ],
)
def test_boolean_coercion(value, expected):
    vo = BoolVO(flag=value)
    assert vo.flag == expected
